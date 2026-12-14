"""
Módulo de Captura Acústica Anti-Ruido para Kiosco en Plaza Pública (`audio_plaza_filter.py`).

Diseñado para operar en exteriores (plazas, pasillos con tráfico, viento y murmullo lejano)
en Windows y Raspberry Pi 4 Modelo B sin requerir GPU:

1. Filtro Pasa-Banda Butterworth de 4to orden (120 Hz - 3800 Hz): elimina retumbe grave de
   autobuses, motos y viento en el micrófono, así como siseo agudo.
2. Detector de Voz Humana Cercana (Spectral Formant VAD + Compuerta Dinámica SNR):
   evalúa relación de energía vocal (280-3000 Hz), planitud espectral (Wiener entropy)
   y exige que la voz supere en +6 dB el piso móvil del ruido ambiente de la plaza,
   ignorando conversaciones de peatones lejanos.
3. Sustracción Espectral de Ruido (`noisereduce`) + Normalización Automática de Ganancia (AGC):
   resta la huella real de ruido capturada medio segundo antes de que el visitante hablara.
4. Transcripción con soporte opcional para Whisper (`whisper-large-v3-turbo` vía Groq API gratuita)
   con diccionario de nombres propios de Los Teques / Guaicaipuro, y respaldo automático
   a Google Speech Recognition (`es-VE`) usando el audio ya filtrado.
"""

import collections
import io
import logging
import os
import time
import wave
from pathlib import Path
from typing import Callable, Deque, List, Optional, Tuple

import numpy as np
import pyaudio
import requests
import speech_recognition as sr
from dotenv import load_dotenv
from scipy import signal

# Nota: `noisereduce` se importa de forma diferida dentro de `clean_plaza_audio`
# para evitar cargar `matplotlib` al arrancar la interfaz gráfica PyQt6.
nr = None

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)
if not (BASE_DIR / ".env").exists() and (BASE_DIR / "web_kiosk" / ".env").exists():
    load_dotenv(BASE_DIR / "web_kiosk" / ".env", override=False)

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_SAMPLES = 512  # 32 ms por bloque a 16 kHz
LOWCUT_HZ = 120.0
HIGHCUT_HZ = 3800.0

# Vocabulario local para guiar a Whisper cuando GROQ_API_KEY esté configurada
LOCAL_VOCAB_PROMPT = (
    "Preguntas en español sobre historia y cultura de Venezuela, estado Miranda, Los Teques y "
    "Municipio Guaicaipuro: Cacique Guaicaipuro, Francisco de Miranda, Simón Bolívar, Farith Fraija, "
    "Urquía, Baruta, Tiaora, Miquilén, Carrizal, Cecilio Acosta, El Jarillo, Tácata, Paracotos, "
    "Altagracia de la Montaña, San Pedro, Yender Alcalá, Elio Serrano, Freddy Martínez, Raúl Salmerón, "
    "Raúl Pagés, Néstor Cavalieri, Ambrosio Plaza, Roque Pinto, Rómulo Gallegos, Arturo Michelena, "
    "tequeño, joropo, araguaney, orquídea, tasa del dólar BCV."
)

_recognizer = sr.Recognizer()


def build_voice_bandpass_sos(sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    nyq = 0.5 * sample_rate
    low = max(0.01, LOWCUT_HZ / nyq)
    high = min(0.98, HIGHCUT_HZ / nyq)
    return signal.butter(4, [low, high], btype="bandpass", output="sos")


_BANDPASS_SOS = build_voice_bandpass_sos(SAMPLE_RATE)


def analyze_voice_frame(frame_f32: np.ndarray, sample_rate: int = SAMPLE_RATE) -> Tuple[float, float, float]:
    """
    Calcula en <0.2 ms:
    - rms: energía RMS del bloque ya filtrado en banda vocal.
    - vocal_ratio: fracción de potencia concentrada en formantes principales (260 - 3100 Hz).
    - flatness: planitud espectral (0 = armónicos puros de voz, 1 = ruido blanco/viento).
    """
    rms = float(np.sqrt(np.mean(frame_f32 * frame_f32) + 1e-12))
    if rms < 1e-5:
        return rms, 0.0, 1.0

    windowed = frame_f32 * np.hanning(len(frame_f32))
    spectrum = np.fft.rfft(windowed)
    psd = (np.abs(spectrum) ** 2) + 1e-12
    freqs = np.fft.rfftfreq(len(frame_f32), d=1.0 / sample_rate)

    band_mask = (freqs >= 130.0) & (freqs <= 3700.0)
    vocal_mask = (freqs >= 260.0) & (freqs <= 3100.0)

    total_power = float(np.sum(psd[band_mask])) + 1e-12
    vocal_power = float(np.sum(psd[vocal_mask]))
    vocal_ratio = vocal_power / total_power

    psd_band = psd[band_mask]
    geom_mean = float(np.exp(np.mean(np.log(psd_band))))
    arith_mean = float(np.mean(psd_band)) + 1e-12
    flatness = geom_mean / arith_mean

    return rms, vocal_ratio, flatness


def clean_plaza_audio(
    speech_f32: np.ndarray,
    noise_f32: Optional[np.ndarray] = None,
    sample_rate: int = SAMPLE_RATE,
) -> np.ndarray:
    """
    Aplica filtrado pasa-banda sin desfase + sustracción espectral de ruido de plaza + AGC suave.
    """
    if len(speech_f32) < sample_rate // 5:
        return speech_f32

    # 1. Filtro pasa-banda cero-fase (120 Hz - 3800 Hz)
    filtered = signal.sosfiltfilt(_BANDPASS_SOS, speech_f32).astype(np.float32)

    # 2. Sustracción espectral de ruido usando la muestra real del ambiente de la plaza
    global nr
    if nr is None:
        try:
            import noisereduce as _nr
            nr = _nr
        except ImportError:
            nr = False
    if nr:
        try:
            noise_clip = None
            if noise_f32 is not None and len(noise_f32) >= sample_rate // 4:
                noise_clip = signal.sosfiltfilt(_BANDPASS_SOS, noise_f32).astype(np.float32)

            filtered = nr.reduce_noise(
                y=filtered,
                sr=sample_rate,
                y_noise=noise_clip,
                prop_decrease=0.82,
                stationary=False,
                n_fft=512,
                win_length=512,
                hop_length=128,
            ).astype(np.float32)
        except Exception as exc:
            logger.warning("Aviso en reducción espectral noisereduce: %s", exc)

    # 3. Normalización automática de volumen (AGC) con limitador suave
    peak = float(np.percentile(np.abs(filtered), 99.5))
    if peak > 0.005:
        gain = min(10.0, 0.82 / peak)
        filtered = np.clip(filtered * gain, -0.98, 0.98)

    return filtered


def float32_to_wav_bytes(audio_f32: np.ndarray, sample_rate: int = SAMPLE_RATE) -> bytes:
    pcm_i16 = np.clip(audio_f32 * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_i16.tobytes())
    return buf.getvalue()


def capture_near_field_utterance(
    total_timeout_sec: float = 25.0,
    max_phrase_sec: float = 11.0,
    silence_end_sec: float = 1.15,
    snr_trigger_ratio: float = 1.95,
    min_abs_rms: float = 0.012,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[Optional[bytes], str]:
    """
    Escucha el micrófono filtrando ruido de plaza en tiempo real.
    Retorna (wav_bytes_limpio, estado) donde estado es 'ok', 'timeout' o 'error'.
    """
    pa = pyaudio.PyAudio()
    stream = None
    try:
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=SAMPLE_RATE,
            input=True,
            frames_per_buffer=FRAME_SAMPLES,
        )
    except Exception as exc:
        logger.error("No se pudo abrir el micrófono PyAudio: %s", exc)
        pa.terminate()
        return None, "error"

    zi = signal.sosfilt_zi(_BANDPASS_SOS) * 0.0

    # Buffers circulares:
    # - pre_roll: 16 bloques (~0.51s) para no cortar la primera sílaba
    # - noise_history: 22 bloques (~0.70s) de ruido puro previo a la voz
    # - ambient_rms_window: ventana de 75 bloques (~2.4s) para estimar piso de ruido por percentil 35
    pre_roll: Deque[np.ndarray] = collections.deque(maxlen=16)
    noise_history: Deque[np.ndarray] = collections.deque(maxlen=22)
    ambient_rms_window: Deque[float] = collections.deque(maxlen=75)
    recent_voice_flags: Deque[bool] = collections.deque(maxlen=4)

    speech_frames: List[np.ndarray] = []
    frozen_noise_frames: List[np.ndarray] = []

    speaking = False
    start_listen_ts = time.monotonic()
    speech_start_ts = 0.0
    last_voice_ts = 0.0

    if on_status:
        on_status("calibrating")

    try:
        while True:
            now = time.monotonic()

            if not speaking and (now - start_listen_ts) > total_timeout_sec:
                return None, "timeout"

            raw = stream.read(FRAME_SAMPLES, exception_on_overflow=False)
            raw_f32 = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

            # Filtrado pasa-banda en tiempo real
            filt_f32, zi = signal.sosfilt(_BANDPASS_SOS, raw_f32, zi=zi)
            filt_f32 = filt_f32.astype(np.float32)

            rms, vocal_ratio, flatness = analyze_voice_frame(filt_f32, SAMPLE_RATE)

            # Fase inicial rápida de 0.38s (12 bloques) para sembrar el piso de ruido de la plaza
            if len(ambient_rms_window) < 12 and not speaking:
                ambient_rms_window.append(rms)
                pre_roll.append(raw_f32)
                noise_history.append(raw_f32)
                if len(ambient_rms_window) == 12 and on_status:
                    on_status("listening")
                continue

            ambient_floor = float(np.percentile(ambient_rms_window, 35)) if ambient_rms_window else 0.008
            dynamic_threshold = max(min_abs_rms, ambient_floor * snr_trigger_ratio)

            # Una vez que ya empezó a hablar, permitimos que las colas de palabra bajen un poco más
            active_threshold = dynamic_threshold * (0.68 if speaking else 1.0)
            is_human_voice = (
                rms >= active_threshold
                and vocal_ratio >= (0.50 if speaking else 0.57)
                and flatness <= (0.50 if speaking else 0.43)
            )

            recent_voice_flags.append(is_human_voice)

            if not speaking:
                if not is_human_voice:
                    ambient_rms_window.append(rms)
                    if len(pre_roll) == pre_roll.maxlen:
                        # El bloque que sale del pre_roll entra al historial de ruido puro
                        noise_history.append(pre_roll[0])
                pre_roll.append(raw_f32)

                # Exigir al menos 3 bloques vocales de los últimos 4 (~96 ms) para ignorar golpes/aplausos
                if sum(recent_voice_flags) >= 3:
                    speaking = True
                    speech_start_ts = now
                    last_voice_ts = now
                    frozen_noise_frames = list(noise_history)
                    speech_frames = list(pre_roll)
                    if on_status:
                        on_status("speaking_detected")
            else:
                speech_frames.append(raw_f32)
                if is_human_voice:
                    last_voice_ts = now

                # Fin de pregunta por silencio continuo o límite de frase
                if (now - last_voice_ts) >= silence_end_sec or (now - speech_start_ts) >= max_phrase_sec:
                    break
    finally:
        if stream is not None:
            try:
                stream.stop_stream()
                stream.close()
            except Exception:
                pass
        pa.terminate()

    if not speech_frames:
        return None, "timeout"

    full_speech = np.concatenate(speech_frames)
    noise_profile = np.concatenate(frozen_noise_frames) if frozen_noise_frames else None

    if on_status:
        on_status("cleaning_audio")

    cleaned_f32 = clean_plaza_audio(full_speech, noise_profile, SAMPLE_RATE)
    return float32_to_wav_bytes(cleaned_f32, SAMPLE_RATE), "ok"


def _transcribe_with_groq_whisper(wav_bytes: bytes) -> Optional[str]:
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not groq_key:
        return None

    try:
        resp = requests.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {groq_key}"},
            files={"file": ("pregunta.wav", wav_bytes, "audio/wav")},
            data={
                "model": "whisper-large-v3-turbo",
                "language": "es",
                "prompt": LOCAL_VOCAB_PROMPT,
                "temperature": "0.0",
                "response_format": "json",
            },
            timeout=6.0,
        )
        if resp.status_code == 200:
            txt = (resp.json().get("text") or "").strip()
            if txt:
                logger.info("Transcripción Groq Whisper exitosa: %s", txt)
                return txt
        else:
            logger.warning("Groq Whisper HTTP %s: %s", resp.status_code, resp.text[:160])
    except Exception as exc:
        logger.warning("Fallo conexión Groq Whisper, usando Google Speech: %s", exc)
    return None


def transcribe_clean_wav(wav_bytes: bytes, language: str = "es-VE") -> Optional[str]:
    """
    Transcribe un WAV ya filtrado de ruido:
    1. Si existe `GROQ_API_KEY` en `.env`, usa `whisper-large-v3-turbo` con vocabulario local.
    2. Por defecto o como respaldo automático, usa `recognize_google` (`es-VE`).
    """
    if not wav_bytes:
        return None

    # Intento 1: Whisper con vocabulario local (si está configurado)
    whisper_txt = _transcribe_with_groq_whisper(wav_bytes)
    if whisper_txt:
        return whisper_txt

    # Intento 2: Google Speech Recognition sobre el audio limpio y normalizado
    with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
        audio_data = _recognizer.record(source)

    try:
        text = _recognizer.recognize_google(audio_data, language=language)
        return text.strip() if text else None
    except sr.UnknownValueError:
        return None
    except sr.RequestError as exc:
        logger.error("Error de red en Google Speech Recognition: %s", exc)
        return None
