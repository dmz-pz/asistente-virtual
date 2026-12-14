import hashlib
import logging
from pathlib import Path
from typing import Tuple

import edge_tts
import requests

from backend.config import TTS_CACHE_DIR, settings

logger = logging.getLogger(__name__)


def _get_edge_voice_params(character_id: str) -> Tuple[str, str, str]:
    if character_id == "miranda":
        return (
            settings.EDGE_VOICE_MIRANDA,
            settings.EDGE_RATE_MIRANDA,
            settings.EDGE_PITCH_MIRANDA,
        )
    return (
        settings.EDGE_VOICE_GUAICAIPURO,
        settings.EDGE_RATE_GUAICAIPURO,
        settings.EDGE_PITCH_GUAICAIPURO,
    )


def _get_elevenlabs_voice_id(character_id: str) -> str:
    if character_id == "miranda" and settings.ELEVENLABS_VOICE_MIRANDA:
        return settings.ELEVENLABS_VOICE_MIRANDA
    if settings.ELEVENLABS_VOICE_GUAICAIPURO:
        return settings.ELEVENLABS_VOICE_GUAICAIPURO
    # Voice ID pública multilingüe masculina por defecto de ElevenLabs ("Antoni" / "Adam")
    return "pNInz6obpgDQGcFmaJgB"


async def _synthesize_edge(text: str, character_id: str, out_path: Path) -> None:
    voice, rate, pitch = _get_edge_voice_params(character_id)
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    await communicate.save(str(out_path))


def _synthesize_elevenlabs(text: str, character_id: str, out_path: Path) -> None:
    if not settings.ELEVENLABS_API_KEY:
        raise RuntimeError("ELEVENLABS_API_KEY no está configurada en .env")

    voice_id = _get_elevenlabs_voice_id(character_id)
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": settings.ELEVENLABS_API_KEY,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    payload = {
        "text": text,
        "model_id": settings.ELEVENLABS_MODEL,
        "voice_settings": {"stability": 0.55, "similarity_boost": 0.78},
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=15.0)
    resp.raise_for_status()
    out_path.write_bytes(resp.content)


async def synthesize_speech(text: str, character_id: str = "guaicaipuro") -> str:
    """
    Genera audio MP3 usando el proveedor configurado ('edge' gratis por defecto, o 'elevenlabs'),
    con caché SHA-256 en disco para que saludos y respuestas frecuentes tengan 0 ms de espera.
    Retorna el nombre del archivo en caché.
    """
    provider = settings.TTS_PROVIDER
    if provider == "elevenlabs" and settings.ELEVENLABS_API_KEY:
        voice_sig = f"elevenlabs|{settings.ELEVENLABS_MODEL}|{_get_elevenlabs_voice_id(character_id)}"
    else:
        provider = "edge"
        v, r, p = _get_edge_voice_params(character_id)
        voice_sig = f"edge|{v}|{r}|{p}"

    digest = hashlib.sha256(f"{voice_sig}|{text.strip()}".encode("utf-8")).hexdigest()[:24]
    filename = f"{character_id}_{digest}.mp3"
    cache_file = TTS_CACHE_DIR / filename

    if cache_file.exists() and cache_file.stat().st_size > 256:
        return filename

    try:
        if provider == "elevenlabs":
            _synthesize_elevenlabs(text, character_id, cache_file)
        else:
            await _synthesize_edge(text, character_id, cache_file)
    except Exception as exc:
        logger.warning("Fallo con proveedor TTS '%s' (%s). Intentando respaldo Edge-TTS...", provider, exc)
        if provider != "edge":
            await _synthesize_edge(text, character_id, cache_file)
        else:
            raise

    return filename
