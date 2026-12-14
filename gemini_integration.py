import requests
import json
import time
import os
import logging

logging.basicConfig(
    filename="app.log",
    level=logging.DEBUG,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

# --- CONFIGURACIÓN DE API ---
# Se recomienda usar variables de entorno por seguridad.
API_KEY = os.environ.get('GEMINI_API_KEY') or "TU_API_KEY_AQUI"

# URL actualizada al modelo v1beta estable
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-latest:generateContent"
def get_gemini_response(user_prompt):
    """
    Envía un prompt a la API de Gemini y devuelve la respuesta de texto.
    """
    if not API_KEY or API_KEY == "AIzaSyBKvaka2O8CzPYAvkvt7kPkN9NLQPfkOlg":
        logging.error("La clave API no está configurada correctamente.")
        return "ERROR: Configura tu GEMINI_API_KEY."

    # La API Key se pasa como parámetro en la query string
    params = {'key': API_KEY}
    headers = {'Content-Type': 'application/json'}

    system_instruction = {
        "parts": [
            {"text": """
                Tu comportamiento debe ser educativo, informativo y neutral, enfocado exclusivamente en la historia, cultura, geografía, arte, tecnología, tradiciones y gastronomía de Venezuela y el mundo.
                
                ***REGLAS DE RESPUESTA ESTRICTAS:***
                1. **Límite de Párrafos:** MÁXIMO 2 párrafos concisos, sin títulos.
                2. **Temas Prohibidos:** Prohibida la política partidista, violencia o figuras post-1958.
                3. **Redirección:** Redirige cortésmente a temas culturales si se tocan temas sensibles.
                4. **Tono:** Objetivo y académico. 
                5. **Límite de caracteres:** Máximo 200 caracteres.
                6. **Estilo:** Respuestas cortas y directas.
                """}
        ]
    }
    
    payload = {
        "contents": [{"parts": [{"text": user_prompt}]}],
        "systemInstruction": system_instruction
    }
    
    retry_count = 0
    max_retries = 3

    while retry_count < max_retries:
        try:
            # Se pasan los params por separado para mayor claridad
            response = requests.post(API_URL, headers=headers, params=params, data=json.dumps(payload))
            response.raise_for_status()
            
            result = response.json()
            # Acceso seguro a la estructura de respuesta de Gemini 1.5
            candidate = result.get('candidates', [{}])[0]
            parts = candidate.get('content', {}).get('parts', [])
            
            if parts:
                text_response = parts[0].get('text', '')
                logging.info(f"Respuesta recibida correctamente.")
                return text_response
            else:
                logging.error("Estructura de respuesta inesperada.")
                return "No se pudo generar una respuesta válida."

        except requests.exceptions.HTTPError as http_err:
            if http_err.response.status_code in [429, 500, 503] and retry_count < max_retries - 1:
                time.sleep(2 ** retry_count)
                retry_count += 1
            else:
                logging.error(f"Error HTTP: {http_err}")
                return "Error de conexión con el servidor."
        except Exception as e:
            logging.error(f"Error: {e}")
            return "Ocurrió un error inesperado."
            
    return "No se pudo obtener respuesta tras varios intentos."

if __name__ == '__main__':
    pregunta = "¿Que es el casabe?"
    respuesta = get_gemini_response(pregunta)
    print(f"Pregunta: {pregunta}\nRespuesta: {respuesta}")