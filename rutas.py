import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CARPETA_SELECCIONADA = "guaicaipuro"  # Valor por defecto corregido


def set_carpeta(nombre: str) -> None:
    global CARPETA_SELECCIONADA
    if nombre:
        CARPETA_SELECCIONADA = nombre


def get_carpeta() -> str:
    return CARPETA_SELECCIONADA


def get_video_path(filename: str) -> str:
    return os.path.join(BASE_DIR, CARPETA_SELECCIONADA, filename)
