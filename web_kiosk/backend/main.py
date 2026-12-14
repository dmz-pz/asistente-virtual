import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.config import BASE_DIR, TTS_CACHE_DIR, settings
from backend.database import (
    delete_entry_by_id,
    get_connection,
    init_db,
    list_entries,
    update_entry_by_id,
    upsert_entry,
)
from backend.services.llm_service import CHARACTERS, generate_answer
from backend.services.stt_service import transcribe_audio_bytes
from backend.services.tts_service import synthesize_speech

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("indio_web_kiosk")

FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # Precalentar en segundo plano los saludos TTS de ambos personajes para respuesta instantánea (0 ms)
    async def _warm_greetings():
        for cid, cfg in CHARACTERS.items():
            try:
                await synthesize_speech(cfg["greeting"], cid)
                logger.info("Saludo TTS precalentado en caché para '%s'.", cid)
            except Exception as exc:
                logger.warning("No se pudo precalentar saludo de '%s': %s", cid, exc)

    asyncio.create_task(_warm_greetings())
    yield


app = FastAPI(title="Asistente Histórico-Cultural Web Kiosk", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    character: str = "guaicaipuro"
    text: str


class GreetRequest(BaseModel):
    character: str = "guaicaipuro"


class KnowledgePayload(BaseModel):
    entidad: str
    contenido: str
    preguntas_clave: List[str] = []
    personaje: str = "ambos"
    categoria: str = "historia_cultura"


def _verify_admin_pin(x_admin_pin: Optional[str]) -> None:
    if settings.ADMIN_PIN and x_admin_pin != settings.ADMIN_PIN:
        raise HTTPException(status_code=401, detail="PIN de administrador inválido.")


@app.get("/api/health")
def api_health():
    conn = get_connection()
    try:
        count = conn.execute("SELECT COUNT(*) FROM knowledge_entries").fetchone()[0]
    finally:
        conn.close()
    return {
        "status": "ok",
        "knowledge_entries": count,
        "tts_provider": settings.TTS_PROVIDER,
        "gemini_configured": bool(settings.GEMINI_API_KEY and settings.GEMINI_API_KEY != "TU_API_KEY_AQUI"),
    }


@app.get("/api/characters")
def api_characters():
    return {
        cid: {
            "id": cfg["id"],
            "name": cfg["name"],
            "subtitle": cfg["subtitle"],
            "accent_color": cfg["accent_color"],
            "greeting": cfg["greeting"],
        }
        for cid, cfg in CHARACTERS.items()
    }


@app.post("/api/greet")
async def api_greet(req: GreetRequest):
    cid = req.character if req.character in CHARACTERS else "guaicaipuro"
    greeting_text = CHARACTERS[cid]["greeting"]
    audio_url = None
    try:
        fname = await synthesize_speech(greeting_text, cid)
        audio_url = f"/api/audio/{fname}"
    except Exception as exc:
        logger.error("Error generando audio de saludo: %s", exc)
    return {"character": cid, "reply_text": greeting_text, "audio_url": audio_url}


@app.post("/api/ask")
async def api_ask(req: AskRequest):
    cid = req.character if req.character in CHARACTERS else "guaicaipuro"
    result = await asyncio.to_thread(generate_answer, req.text, cid)
    audio_url = None
    try:
        fname = await synthesize_speech(result["reply_text"], cid)
        audio_url = f"/api/audio/{fname}"
    except Exception as exc:
        logger.error("Error sintetizando respuesta TTS: %s", exc)

    return {
        "character": cid,
        "transcript": req.text,
        "reply_text": result["reply_text"],
        "matched_topic": result["matched_topic"],
        "source": result["source"],
        "audio_url": audio_url,
    }


@app.post("/api/voice-ask")
async def api_voice_ask(
    character: str = Form("guaicaipuro"),
    audio: UploadFile = File(...),
):
    """Recibe el audio del micrófono del kiosco, lo transcribe, consulta RAG+IA y devuelve el MP3 en un solo viaje."""
    cid = character if character in CHARACTERS else "guaicaipuro"
    raw_bytes = await audio.read()
    try:
        transcript = await asyncio.to_thread(transcribe_audio_bytes, raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if not transcript:
        no_hear_msg = "No logré escucharte con claridad. Acércate un poco al micrófono e inténtalo de nuevo."
        audio_url = None
        try:
            fname = await synthesize_speech(no_hear_msg, cid)
            audio_url = f"/api/audio/{fname}"
        except Exception:
            pass
        return {
            "character": cid,
            "transcript": "",
            "reply_text": no_hear_msg,
            "matched_topic": None,
            "source": "no_speech",
            "audio_url": audio_url,
        }

    result = await asyncio.to_thread(generate_answer, transcript, cid)
    audio_url = None
    try:
        fname = await synthesize_speech(result["reply_text"], cid)
        audio_url = f"/api/audio/{fname}"
    except Exception as exc:
        logger.error("Error sintetizando respuesta TTS: %s", exc)

    return {
        "character": cid,
        "transcript": transcript,
        "reply_text": result["reply_text"],
        "matched_topic": result["matched_topic"],
        "source": result["source"],
        "audio_url": audio_url,
    }


@app.get("/api/audio/{filename}")
def api_audio(filename: str):
    safe_name = Path(filename).name
    target = TTS_CACHE_DIR / safe_name
    if not target.exists():
        raise HTTPException(status_code=404, detail="Archivo de audio no encontrado.")
    return FileResponse(str(target), media_type="audio/mpeg")


# --- Endpoints de Administración de Base de Conocimiento (/admin) ---


@app.get("/api/knowledge")
def api_list_knowledge(personaje: Optional[str] = None, q: Optional[str] = None):
    return {"items": list_entries(personaje=personaje, search=q, limit=500)}


@app.post("/api/knowledge")
def api_create_knowledge(payload: KnowledgePayload, x_admin_pin: Optional[str] = Header(default=None)):
    _verify_admin_pin(x_admin_pin)
    entry_id = upsert_entry(
        entidad=payload.entidad,
        contenido=payload.contenido,
        preguntas_clave=payload.preguntas_clave,
        personaje=payload.personaje,
        categoria=payload.categoria,
        video_origen=f"manual_{payload.entidad.lower()[:24]}",
        fuente="admin_manual",
    )
    return {"id": entry_id, "status": "created"}


@app.put("/api/knowledge/{entry_id}")
def api_update_knowledge(entry_id: int, payload: KnowledgePayload, x_admin_pin: Optional[str] = Header(default=None)):
    _verify_admin_pin(x_admin_pin)
    ok = update_entry_by_id(
        entry_id=entry_id,
        entidad=payload.entidad,
        contenido=payload.contenido,
        preguntas_clave=payload.preguntas_clave,
        personaje=payload.personaje,
        categoria=payload.categoria,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Registro no encontrado.")
    return {"id": entry_id, "status": "updated"}


@app.delete("/api/knowledge/{entry_id}")
def api_delete_knowledge(entry_id: int, x_admin_pin: Optional[str] = Header(default=None)):
    _verify_admin_pin(x_admin_pin)
    ok = delete_entry_by_id(entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Registro no encontrado.")
    return {"id": entry_id, "status": "deleted"}


# --- Rutas Frontend ---


@app.get("/admin")
def serve_admin():
    return FileResponse(str(FRONTEND_DIR / "admin.html"))


@app.get("/")
def serve_index():
    return FileResponse(str(FRONTEND_DIR / "index.html"))


app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
