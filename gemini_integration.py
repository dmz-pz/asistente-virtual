import logging
import os
import re
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env", override=True)
if not (BASE_DIR / ".env").exists() and (BASE_DIR / "web_kiosk" / ".env").exists():
    load_dotenv(BASE_DIR / "web_kiosk" / ".env", override=True)

_INVALID_KEYS = set()


def _clean_response_text(text: str) -> str:
    cleaned = re.sub(r"[*_#`~>]+", "", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def get_gemini_response(user_prompt: str, character: str = "guaicaipuro") -> str:
    """
    Consulta Gemini con personalidad del personaje activo, reglas concisas para lectura en kiosco
    y manejo seguro de claves vencidas/errores de red.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or api_key in ("TU_API_KEY_AQUI", "AIzaSyBKvaka2O8CzPYAvkvt7kPkN9NLQPfkOlg") or api_key in _INVALID_KEYS:
        logging.warning("GEMINI_API_KEY no configurada o inválida.")
        return "En este momento solo puedo responder sobre los temas históricos registrados en mi memoria local."

    persona = (
        "Hablas en primera persona como Francisco de Miranda (El Precursor, 1750-1816)."
        if character == "miranda"
        else "Hablas en primera persona como el Cacique Guaicaipuro, líder histórico indígena de Los Teques."
    )

    system_instruction = {
        "parts": [
            {
                "text": (
                    f"{persona} Tu comportamiento es educativo, respetuoso y enfocado en la historia, "
                    "cultura, geografía, tradiciones, símbolos y gastronomía de Venezuela y el mundo.\n"
                    "REGLAS ESTRICTAS:\n"
                    "1. Responde en texto corrido natural para ser leído en voz alta, SIN viñetas ni asteriscos.\n"
                    "2. Máximo 2 a 3 oraciones breves (alrededor de 240 caracteres).\n"
                    "3. Evita política partidista, insultos o violencia; redirige con cortesía a temas culturales."
                )
            }
        ]
    }

    payload = {
        "contents": [{"parts": [{"text": user_prompt}]}],
        "systemInstruction": system_instruction,
        "generationConfig": {"temperature": 0.45, "maxOutputTokens": 200},
    }

    headers = {"Content-Type": "application/json"}
    models = [os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip(), "gemini-2.0-flash"]

    for model_name in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        for retry in range(2):
            try:
                resp = requests.post(url, headers=headers, params={"key": api_key}, json=payload, timeout=8.0)
                if resp.status_code in (400, 401, 403):
                    _INVALID_KEYS.add(api_key)
                    logging.error("GEMINI_API_KEY rechazada por Google (HTTP %s).", resp.status_code)
                    return "Por favor actualiza la clave GEMINI_API_KEY en el archivo .env para consultas abiertas."
                if resp.status_code in (429, 500, 503) and retry == 0:
                    time.sleep(1.0)
                    continue
                if resp.status_code == 404:
                    break
                resp.raise_for_status()

                result = resp.json()
                candidates = result.get("candidates") or []
                if candidates:
                    parts = candidates[0].get("content", {}).get("parts") or []
                    if parts and parts[0].get("text"):
                        return _clean_response_text(parts[0]["text"])
            except requests.RequestException as exc:
                logging.error("Error de red consultando Gemini (%s): %s", model_name, exc)
                break

    return "Lo siento, hubo un inconveniente temporal de conexión para consultar esa pregunta."
