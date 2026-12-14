import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)

DATA_DIR = BASE_DIR / "data"
TTS_CACHE_DIR = DATA_DIR / "tts_cache"
DATA_DIR.mkdir(parents=True, exist_ok=True)
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)


class Settings:
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()

    TTS_PROVIDER: str = os.getenv("TTS_PROVIDER", "edge").strip().lower()

    EDGE_VOICE_GUAICAIPURO: str = os.getenv("EDGE_VOICE_GUAICAIPURO", "es-VE-SebastianNeural").strip()
    EDGE_RATE_GUAICAIPURO: str = os.getenv("EDGE_RATE_GUAICAIPURO", "-4%").strip()
    EDGE_PITCH_GUAICAIPURO: str = os.getenv("EDGE_PITCH_GUAICAIPURO", "-6Hz").strip()

    EDGE_VOICE_MIRANDA: str = os.getenv("EDGE_VOICE_MIRANDA", "es-ES-AlvaroNeural").strip()
    EDGE_RATE_MIRANDA: str = os.getenv("EDGE_RATE_MIRANDA", "+0%").strip()
    EDGE_PITCH_MIRANDA: str = os.getenv("EDGE_PITCH_MIRANDA", "-2Hz").strip()

    ELEVENLABS_API_KEY: str = os.getenv("ELEVENLABS_API_KEY", "").strip()
    ELEVENLABS_MODEL: str = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2").strip()
    ELEVENLABS_VOICE_GUAICAIPURO: str = os.getenv("ELEVENLABS_VOICE_GUAICAIPURO", "").strip()
    ELEVENLABS_VOICE_MIRANDA: str = os.getenv("ELEVENLABS_VOICE_MIRANDA", "").strip()

    ADMIN_PIN: str = os.getenv("ADMIN_PIN", "1234").strip()
    HOST: str = os.getenv("HOST", "0.0.0.0").strip()
    PORT: int = int(os.getenv("PORT", "8000"))


settings = Settings()
