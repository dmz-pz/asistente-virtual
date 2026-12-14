import http.client
import json
import logging


def obtener_tasa_dolar():
    """Obtiene la tasa oficial USD del BCV con timeout seguro para kiosco."""
    conn = None
    try:
        conn = http.client.HTTPSConnection("ve.dolarapi.com", timeout=5)
        conn.request("GET", "/v1/dolares/oficial")
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        diccionario_json = json.loads(response.read().decode("utf-8"))
        return round(float(diccionario_json["promedio"]), 2)
    except Exception as exc:
        logging.error("Error consultando tasa USD BCV: %s", exc)
        return None
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def obtener_tasa_eur():
    """Obtiene la tasa EUR con timeout seguro para kiosco."""
    conn = None
    try:
        conn = http.client.HTTPSConnection("api.dolarvzla.com", timeout=5)
        conn.request("GET", "/public/exchange-rate")
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"HTTP {response.status}")
        diccionario_json = json.loads(response.read().decode("utf-8"))
        return round(float(diccionario_json["current"]["eur"]), 2)
    except Exception as exc:
        logging.error("Error consultando tasa EUR: %s", exc)
        return None
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
