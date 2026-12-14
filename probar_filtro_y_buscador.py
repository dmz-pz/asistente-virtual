"""
Suite de Validación y Diagnóstico en Vivo del Filtro de Plaza y Buscador Fonético.

Modos de uso:
1. Validación automática de ruido sintético de plaza + 20 transcripciones con errores reales:
       .indio\\Scripts\\python.exe probar_filtro_y_buscador.py
2. Prueba en vivo con tu micrófono físico:
       .indio\\Scripts\\python.exe probar_filtro_y_buscador.py --mic
"""

import argparse
import os
import sys
from pathlib import Path

import numpy as np

from audio_plaza_filter import (
    SAMPLE_RATE,
    analyze_voice_frame,
    capture_near_field_utterance,
    clean_plaza_audio,
    transcribe_clean_wav,
)
from datos_sqlite import set_video_folder
from rutas import set_carpeta
from transcripcion_audio3 import resolver_texto_transcrito


def test_dsp_noise_rejection():
    print("\n=== 1. PRUEBA MATEMÁTICA DEL FILTRO ACÚSTICO DE PLAZA (DSP) ===")
    t = np.linspace(0, 2.0, SAMPLE_RATE * 2, endpoint=False, dtype=np.float32)

    # Señal limpia simulando armónicos de voz humana (440 Hz + 880 Hz + 1320 Hz)
    clean_voice = 0.32 * np.sin(2 * np.pi * 440 * t) + 0.18 * np.sin(2 * np.pi * 880 * t) + 0.1 * np.sin(2 * np.pi * 1320 * t)

    # Ruido fuerte de plaza: motor grave de autobús (55 Hz + 80 Hz) + siseo agudo (5500 Hz) + viento blanco
    rng = np.random.default_rng(42)
    bus_rumble = 0.55 * np.sin(2 * np.pi * 55 * t) + 0.40 * np.sin(2 * np.pi * 80 * t)
    high_hiss = 0.25 * np.sin(2 * np.pi * 5500 * t)
    white_wind = 0.14 * rng.standard_normal(len(t)).astype(np.float32)

    pure_plaza_noise = bus_rumble + high_hiss + white_wind
    noisy_input = clean_voice + pure_plaza_noise

    # Medir energía de ruido grave (<110 Hz) antes y después de clean_plaza_audio
    cleaned = clean_plaza_audio(noisy_input, noise_f32=pure_plaza_noise[: SAMPLE_RATE // 2], sample_rate=SAMPLE_RATE)

    freqs = np.fft.rfftfreq(len(t), d=1.0 / SAMPLE_RATE)
    spec_before = np.abs(np.fft.rfft(noisy_input)) ** 2
    spec_after = np.abs(np.fft.rfft(cleaned)) ** 2

    low_mask = freqs < 100.0
    high_mask = freqs > 4200.0
    voice_mask = (freqs >= 350.0) & (freqs <= 1500.0)

    low_reduction_db = 10 * np.log10((np.sum(spec_before[low_mask]) + 1e-9) / (np.sum(spec_after[low_mask]) + 1e-9))
    high_reduction_db = 10 * np.log10((np.sum(spec_before[high_mask]) + 1e-9) / (np.sum(spec_after[high_mask]) + 1e-9))
    _, vocal_ratio, flatness = analyze_voice_frame(cleaned[:512], SAMPLE_RATE)

    print(f"  Atenuación de motores/viento grave (<100 Hz): -{low_reduction_db:.1f} dB")
    print(f"  Atenuación de siseo agudo (>4200 Hz):         -{high_reduction_db:.1f} dB")
    print(f"  Concentración vocal resultante:               {vocal_ratio * 100:.1f}% (planitud={flatness:.3f})")
    assert low_reduction_db > 25.0, "El filtro debe atenuar al menos 25 dB el ruido grave de motores/viento"
    assert high_reduction_db > 25.0, "El filtro debe atenuar al menos 25 dB el ruido agudo"
    print("  [OK] Filtro acústico pasa-banda + sustracción espectral verificado.")


def test_phonetic_and_fuzzy_video_matching():
    print("\n=== 2. PRUEBA DE PRECISIÓN CON TRANSCRIPCIONES RUIDOSAS DE PLAZA ===")
    cases = [
        ("guaicaipuro", "quien es fari freya", ("farith.mp4", "alcalde.mp4")),
        ("guaicaipuro", "el alcalde de los teques", ("farith.mp4", "alcalde.mp4")),
        ("guaicaipuro", "hablame sobre sesilio akosta", ("acosta.mp4",)),
        ("miranda", "quien fue ambrocio plasa", ("ambrosio.mp4",)),
        ("guaicaipuro", "dame la biografia de simon boliar", ("bolivar.mp4",)),
        ("guaicaipuro", "quien era francisco espjo", ("espejo.mp4",)),
        ("miranda", "quien es gender alcala", ("alcala.mp4",)),
        ("guaicaipuro", "cuales son las parrokias de guaikaypuro", ("parroquias.mp4",)),
        ("guaicaipuro", "hablame sobre el tequeno", ("tequeño.mp4",)),
        ("guaicaipuro", "quien es el gobernador de miranda", ("gobernador.mp4", "elio.mp4")),
        ("guaicaipuro", "por que se llama los teques", ("teques.mp4",)),
        ("guaicaipuro", "quien fue tu esposa", ("esposa.mp4",)),
        ("miranda", "quien fue tu esposa", ("esposa.mp4",)),
        ("guaicaipuro", "quien fue urkia", ("urquia.mp4",)),
        ("guaicaipuro", "cual era tu lengua indigena", ("lengua.mp4",)),
        ("miranda", "cuentame tu biografia", ("biografia.mp4",)),
        ("miranda", "quien fue el indio guaicaipuro", ("indio.mp4",)),
        ("guaicaipuro", "donde queda educacion inicial el indio guaicaipuro", ("iguaicaipuro.mp4",)),
        ("guaicaipuro", "quien fue francisco de miranda", ("miranda.mp4",)),
        ("guaicaipuro", "en cuanto esta el dolar hoy", ("DOLAR::",)),
        ("guaicaipuro", "hasta luego muchas gracias", ("despedida.mp4",)),
    ]

    passed = 0
    for personaje, noisy_text, expected_tuple in cases:
        set_carpeta(personaje)
        set_video_folder(personaje)
        res = resolver_texto_transcrito(noisy_text)
        ok = any(
            res.startswith(exp) if exp.endswith("::") else Path(res).name.lower() == exp.lower()
            for exp in expected_tuple
        )
        status = "OK" if ok else "FAIL"
        shown = res if res.startswith("DOLAR::") else f"{personaje}/{Path(res).name}"
        print(f"  [{status}] ({personaje}) '{noisy_text}' -> {shown}")
        if ok:
            passed += 1

    print(f"\n  Resultado: {passed}/{len(cases)} aciertos ({passed * 100 // len(cases)}%).")
    assert passed == len(cases), f"Fallaron {len(cases) - passed} casos de prueba."


def run_live_mic_test(character: str):
    set_carpeta(character)
    set_video_folder(character)
    print(f"\n=== PRUEBA DE MICRÓFONO EN VIVO (Personaje: {character}) ===")
    print("Habla frente al micrófono haciendo una pregunta (tienes hasta 15 segundos)...")
    wav_bytes, st = capture_near_field_utterance(
        total_timeout_sec=15.0,
        on_status=lambda code: print(f"  [Estado Mic]: {code}"),
    )
    if st != "ok" or not wav_bytes:
        print(f"No se capturó voz cercana (estado={st}).")
        return
    out_wav = Path("muestra_limpia_plaza.wav")
    out_wav.write_bytes(wav_bytes)
    print(f"Audio limpio guardado en: {out_wav.resolve()} ({len(wav_bytes)} bytes)")
    texto = transcribe_clean_wav(wav_bytes)
    print(f"Transcripción obtenida: '{texto}'")
    if texto:
        res = resolver_texto_transcrito(texto)
        print(f"Acción / Video seleccionado: {res}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mic", action="store_true", help="Realizar prueba real hablando por el micrófono.")
    parser.add_argument("--personaje", default="guaicaipuro", choices=["guaicaipuro", "miranda"])
    args = parser.parse_args()

    test_dsp_noise_rejection()
    test_phonetic_and_fuzzy_video_matching()
    if args.mic:
        run_live_mic_test(args.personaje)
