import io
import logging
import wave
from typing import Optional

import av
import speech_recognition as sr

logger = logging.getLogger(__name__)
_recognizer = sr.Recognizer()


def convert_audio_bytes_to_wav(raw_bytes: bytes) -> bytes:
    """
    Convierte cualquier formato grabado por el navegador (WebM/Opus, Ogg, MP4, WAV)
    a WAV PCM 16-bit mono 16kHz en memoria usando PyAV (compatible con Windows y Raspberry Pi Linux).
    """
    container = av.open(io.BytesIO(raw_bytes))
    try:
        audio_stream = next((s for s in container.streams if s.type == "audio"), None)
        if audio_stream is None:
            raise ValueError("El archivo recibido no contiene pista de audio.")

        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        pcm_chunks = []

        for frame in container.decode(audio_stream):
            for rf in resampler.resample(frame):
                pcm_chunks.append(bytes(rf.planes[0])[: rf.samples * 2])

        for rf in resampler.resample(None):
            pcm_chunks.append(bytes(rf.planes[0])[: rf.samples * 2])

        pcm_data = b"".join(pcm_chunks)
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(pcm_data)
        return wav_buf.getvalue()
    finally:
        container.close()


def transcribe_audio_bytes(raw_bytes: bytes, language: str = "es-VE") -> Optional[str]:
    """Transcribe audio capturado en el navegador del kiosco a texto en español."""
    if not raw_bytes or len(raw_bytes) < 200:
        return None

    wav_bytes = convert_audio_bytes_to_wav(raw_bytes)
    with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
        audio_data = _recognizer.record(source)

    try:
        text = _recognizer.recognize_google(audio_data, language=language)
        return text.strip() if text else None
    except sr.UnknownValueError:
        return None
    except sr.RequestError as exc:
        logger.error("Error de conexión con servicio STT: %s", exc)
        raise RuntimeError("No fue posible conectar con el servicio de transcripción de voz.") from exc
