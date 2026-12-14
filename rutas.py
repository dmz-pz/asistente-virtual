# rutas.py
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CARPETA_SELECCIONADA = "guacaipuro"  # Valor por defecto

def set_carpeta(nombre):
    global CARPETA_SELECCIONADA
    CARPETA_SELECCIONADA = nombre

def get_video_path(filename):
    return os.path.join(BASE_DIR, CARPETA_SELECCIONADA, filename)