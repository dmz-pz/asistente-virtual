import time
from typing import Optional
import requests

_CACHE = {"rate": None, "timestamp": 0.0}
_TTL_SECONDS = 900  # 15 minutos


def obtener_tasa_bcv() -> Optional[float]:
    """Obtiene la tasa oficial del dólar BCV con caché de 15 minutos."""
    now = time.time()
    if _CACHE["rate"] is not None and (now - _CACHE["timestamp"]) < _TTL_SECONDS:
        return _CACHE["rate"]

    try:
        resp = requests.get("https://ve.dolarapi.com/v1/dolares/oficial", timeout=4.0)
        resp.raise_for_status()
        data = resp.json()
        promedio = data.get("promedio")
        if promedio is not None:
            rate = round(float(promedio), 2)
            _CACHE["rate"] = rate
            _CACHE["timestamp"] = now
            return rate
    except Exception:
        pass
    return _CACHE["rate"]
