import logging
import re
import time
from typing import Any, Dict, List, Optional

import requests

from backend.config import settings
from backend.services.dolar_service import obtener_tasa_bcv
from backend.services.rag_service import KnowledgeMatch, is_dolar_query, search_knowledge

logger = logging.getLogger(__name__)
_INVALID_GEMINI_KEYS = set()

CHARACTERS: Dict[str, Dict[str, Any]] = {
    "guaicaipuro": {
        "id": "guaicaipuro",
        "name": "Cacique Guaicaipuro",
        "subtitle": "Jefe de Jefes de los Teques y Caracas · Siglo XVI",
        "accent_color": "#d97706",
        "greeting": (
            "Saludos. Soy el Cacique Guaicaipuro, guardián de estas montañas de Los Teques. "
            "Pregúntame sobre nuestra historia, cultura o sobre el municipio Guaicaipuro."
        ),
        "persona_prompt": (
            "Eres el Cacique Guaicaipuro, líder histórico indígena de la nación Teques del siglo XVI "
            "y anfitrión cultural del Municipio Guaicaipuro (Los Teques, estado Miranda, Venezuela). "
            "Hablas en primera persona con voz digna, sabia, cálida y orgullosa de tus raíces."
        ),
    },
    "miranda": {
        "id": "miranda",
        "name": "Francisco de Miranda",
        "subtitle": "El Precursor de la Independencia Americana · 1750–1816",
        "accent_color": "#2563eb",
        "greeting": (
            "Bienvenido. Soy Sebastián Francisco de Miranda, Precursor de la emancipación americana. "
            "Será un honor conversar contigo sobre la historia, cultura y lugares de nuestra tierra."
        ),
        "persona_prompt": (
            "Eres Sebastián Francisco de Miranda y Rodríguez (1750-1816), El Precursor de la Independencia "
            "Americana y anfitrión histórico-cultural del estado Miranda y de Venezuela. "
            "Hablas en primera persona con tono culto, caballeroso, cercano y pedagógico."
        ),
    },
}


def clean_for_speech(text: str) -> str:
    """Limpia asteriscos, encabezados Markdown, listas y exceso de saltos para lectura TTS fluida."""
    if not text:
        return ""
    cleaned = re.sub(r"[*_#`~>]+", "", text)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _call_gemini(user_text: str, character_id: str, context_matches: List[KnowledgeMatch]) -> Optional[str]:
    api_key = settings.GEMINI_API_KEY
    if not api_key or api_key == "TU_API_KEY_AQUI" or api_key in _INVALID_GEMINI_KEYS:
        return None

    char_cfg = CHARACTERS.get(character_id, CHARACTERS["guaicaipuro"])
    context_block = ""
    if context_matches:
        facts = "\n".join(
            f"- [{m.entidad}]: {m.contenido}" for m in context_matches[:3]
        )
        context_block = (
            "\n\nDATOS VERIFICADOS DE LA BASE DE CONOCIMIENTO LOCAL (úsalos con prioridad absoluta si "
            "responden a la consulta del visitante, sin contradecir nombres ni cifras):\n"
            f"{facts}"
        )

    system_text = (
        f"{char_cfg['persona_prompt']}\n\n"
        "REGLAS ESTRICTAS PARA VOZ EN KIOSCO:\n"
        "1. Tu respuesta será leída en voz alta por un sintetizador de voz: escribe texto hablado natural, "
        "SIN viñetas, SIN asteriscos, SIN Markdown y SIN emojis.\n"
        "2. Sé breve y directo: entre 2 y 4 oraciones claras (máximo 420 caracteres), salvo que te pidan "
        "específicamente enumerar algo como las 7 parroquias.\n"
        "3. Enfócate en historia, cultura, geografía, símbolos patrios, gastronomía, tradiciones y datos "
        "informativos del municipio Guaicaipuro, estado Miranda y Venezuela.\n"
        "4. Evita discusiones partidistas, insultos o discursos de odio; si te provocan, redirige con "
        "cortesía hacia la cultura y la historia."
        f"{context_block}"
    )

    models_to_try = [settings.GEMINI_MODEL]
    if "gemini-2.0-flash" not in models_to_try:
        models_to_try.append("gemini-2.0-flash")

    headers = {"Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": user_text}]}],
        "systemInstruction": {"parts": [{"text": system_text}]},
        "generationConfig": {
            "temperature": 0.45,
            "maxOutputTokens": 260,
        },
    }

    for model_name in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        for attempt in range(2):
            try:
                resp = requests.post(url, headers=headers, params={"key": api_key}, json=payload, timeout=9.0)
                if resp.status_code in (400, 401, 403):
                    _INVALID_GEMINI_KEYS.add(api_key)
                    logger.warning(
                        "GEMINI_API_KEY rechazada (HTTP %s). Usando base RAG local sin reintentar clave inválida.",
                        resp.status_code,
                    )
                    return None
                if resp.status_code in (429, 500, 503) and attempt == 0:
                    time.sleep(1.0)
                    continue
                if resp.status_code == 404:
                    break
                resp.raise_for_status()
                data = resp.json()
                candidates = data.get("candidates") or []
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts") or []
                    if parts and parts[0].get("text"):
                        return clean_for_speech(parts[0]["text"])
            except Exception as exc:
                logger.warning("Fallo consultando Gemini (%s): %s", model_name, exc)
                break
    return None


def generate_answer(user_text: str, character_id: str = "guaicaipuro") -> Dict[str, Any]:
    """
    Orquesta la respuesta del personaje combinando:
    1. Herramienta en vivo (tasa oficial BCV si preguntan por el dólar).
    2. Búsqueda RAG local en SQLite (`knowledge.db`).
    3. Generación conversacional en primera persona con Gemini (o respaldo directo RAG si no hay API key).
    """
    char_id = character_id if character_id in CHARACTERS else "guaicaipuro"
    clean_query = (user_text or "").strip()
    if not clean_query:
        return {
            "reply_text": "No alcancé a escucharte bien. Por favor, toca el botón y pregúntame de nuevo.",
            "source": "empty",
            "matched_topic": None,
        }

    # 1. Consulta en vivo de tasa oficial BCV
    if is_dolar_query(clean_query):
        tasa = obtener_tasa_bcv()
        if tasa is not None:
            tasa_fmt = f"{tasa:.2f}".replace(".", ",")
            return {
                "reply_text": f"Según el Banco Central de Venezuela, la tasa oficial del dólar se ubica hoy en {tasa_fmt} bolívares.",
                "source": "dolar_bcv",
                "matched_topic": "Tasa Oficial BCV",
            }

    # 2. Recuperación RAG en SQLite
    matches = search_knowledge(clean_query, character=char_id, top_k=4)
    top_match = matches[0] if matches else None

    # 3. Si el match local es muy fuerte y no hay GEMINI_API_KEY (o para respuesta ultrarrápida exacta)
    gemini_reply = _call_gemini(clean_query, char_id, matches)
    if gemini_reply:
        return {
            "reply_text": gemini_reply,
            "source": "rag+gemini" if top_match else "gemini",
            "matched_topic": top_match.entidad if top_match else None,
        }

    # 4. Respaldo 100% autónomo desde la base de conocimiento local (funciona incluso sin GEMINI_API_KEY)
    if top_match and top_match.score >= 42.0:
        return {
            "reply_text": clean_for_speech(top_match.contenido),
            "source": "local_rag",
            "matched_topic": top_match.entidad,
        }

    return {
        "reply_text": (
            "Qué interesante pregunta. En este momento no tengo ese dato exacto en mis registros locales; "
            "configura la clave de Gemini en el archivo punto env para responder cualquier consulta abierta, "
            "o pregúntame sobre la historia y personajes de Venezuela y del municipio Guaicaipuro."
        ),
        "source": "fallback",
        "matched_topic": None,
    }
