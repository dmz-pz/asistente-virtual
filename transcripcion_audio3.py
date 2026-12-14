"""
Orquestador de Captura Anti-Ruido de Plaza y Resolución de Respuesta (`transcripcion_audio3.py`).

Flujo optimizado de una sola pasada:
1. Captura la pregunta del visitante filtrando ruido de plaza (120-3800 Hz + VAD espectral de cercanía
   + reducción espectral `noisereduce` en `audio_plaza_filter.py`).
2. Transcribe con Whisper + vocabulario local (si `GROQ_API_KEY` está configurada) o Google Speech (`es-VE`).
3. Evalúa en UNA SOLA BÚSQUEDA el comando, tasa BCV/Euro o mejor video `.mp4` mediante el motor
   fonético y difuso de `datos_sqlite.py`.
4. Si no corresponde a ningún video local pero es una consulta abierta válida, delega el texto a Gemini.
"""

import logging
import re
from typing import Callable, Optional

from audio_plaza_filter import capture_near_field_utterance, transcribe_clean_wav
from datos_sqlite import (
    detectar_comando_o_tasa,
    encontrar_categoria_por_similitud_mejorada,
    normalize_query,
    obtener_ruta_video,
)
from dolar import obtener_tasa_dolar, obtener_tasa_eur
from rutas import get_video_path

logger = logging.getLogger(__name__)

PREGUNTA_CUES = (
    "que", "quien", "quienes", "como", "cuando", "donde", "por que", "porque",
    "cual", "cuales", "cuanto", "cuantos", "me puedes", "podrias", "cuentame",
    "hablame", "explicame", "dime", "sabes", "historia de", "biografia de",
)


def es_pregunta_valida(texto: str) -> bool:
    """Verifica si la frase transcrita amerita consulta abierta a Gemini cuando no hay video local."""
    clean = (texto or "").strip()
    if len(clean.split()) < 3:
        return False
    if clean.endswith("?"):
        return True

    norm = normalize_query(clean)
    for cue in PREGUNTA_CUES:
        if re.search(r"\b" + re.escape(cue) + r"\b", norm):
            return True
    return False


def resolver_texto_transcrito(texto: str) -> str:
    """
    Dado un texto transcrito, devuelve en una sola pasada:
    - 'cerrar'
    - 'DOLAR::<mensaje>'
    - ruta absoluta de un video .mp4 (si hay match fonético/difuso o comando de saludo/despedida)
    - el texto de la pregunta (si es pregunta abierta para Gemini)
    - ruta de 'sinrespuesta.mp4' en caso contrario
    """
    clean = (texto or "").strip()
    if not clean:
        return get_video_path("sinrespuesta.mp4")

    # 1. Comandos directos, tasas, despedida, saludo corto o filtro de groserías
    special = detectar_comando_o_tasa(clean)
    if special == "cerrar":
        return "cerrar"
    if special == "tasa_dolar":
        tasa = obtener_tasa_dolar()
        if tasa is not None:
            return f"DOLAR::La tasa oficial del dólar BCV hoy es {tasa:.2f} Bs."
        return "DOLAR::No fue posible consultar la tasa del dólar en este momento."
    if special == "tasa_euro":
        tasa = obtener_tasa_eur()
        if tasa is not None:
            return f"DOLAR::La tasa oficial del euro hoy es {tasa:.2f} Bs."
        return "DOLAR::No fue posible consultar la tasa del euro en este momento."
    if special and special.lower().endswith(".mp4"):
        return special

    # 2. Búsqueda fonética + RapidFuzz sobre los 134 videos .mp4
    categoria, subcategoria = encontrar_categoria_por_similitud_mejorada(clean)
    if categoria and subcategoria:
        return obtener_ruta_video(categoria, subcategoria)

    # 3. Consulta abierta a Gemini si tiene estructura de pregunta o solicitud cultural
    if es_pregunta_valida(clean):
        return clean

    return get_video_path("sinrespuesta.mp4")


def capturar_y_transcribir(video_queue=None, status_callback: Optional[Callable[[str], None]] = None):
    """
    Captura la voz del visitante filtrando el ruido externo de la plaza y deposita
    la acción resultante en `video_queue`.
    """
    print("Iniciando captura con filtro anti-ruido de plaza...")
    max_attempts = 2
    sin_respuesta_video = get_video_path("sinrespuesta.mp4")

    for attempt in range(max_attempts):
        wav_bytes, status = capture_near_field_utterance(
            total_timeout_sec=22.0 if attempt == 0 else 10.0,
            max_phrase_sec=11.0,
            silence_end_sec=1.15,
            on_status=status_callback,
        )

        if status == "timeout" or not wav_bytes:
            print("Tiempo límite alcanzado sin detectar voz cercana frente al kiosco.")
            if video_queue:
                video_queue.put(sin_respuesta_video)
            return

        if status == "error":
            logger.error("Error accediendo al micrófono.")
            if video_queue:
                video_queue.put(sin_respuesta_video)
            return

        if status_callback:
            status_callback("transcribing")

        texto = transcribe_clean_wav(wav_bytes, language="es-VE")
        if not texto:
            print(f"Intento {attempt + 1}: segmento sin palabras inteligibles tras filtrar ruido.")
            if attempt < max_attempts - 1:
                if status_callback:
                    status_callback("listening")
                continue
            if video_queue:
                video_queue.put(sin_respuesta_video)
            return

        print(f"Transcripción limpia obtenida: '{texto}'")
        resultado = resolver_texto_transcrito(texto)
        print(f"Resultado resuelto: {resultado}")
        if video_queue:
            video_queue.put(resultado)
        return
