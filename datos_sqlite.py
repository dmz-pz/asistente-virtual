import os
import sys
import json
import numpy as np
import unicodedata 
# Necesitas importar torch para usar torch.from_numpy y util.cos_sim, asumiendo que Sentence Transformer lo necesita

# IMPORTANTE: Ahora importamos desde el módulo router
# El router decide si usa SQLite o MySQL basándose en la variable de entorno DB_TYPE.
from database_repository import init_db, fetch_all_data, insert_response, update_response 
from gemini_integration import get_gemini_response

# --- Variables Globales ---
preguntas_preestablecidas_db = {} 
respuestas_texto_db = {} 
respuestas_detalladas_db = {}
embeddings_respuestas_db = {} 

STOP_WORDS_ES = {
    'el', 'la', 'los', 'las', 'un', 'una', 'unos', 'unas', 'y', 'e', 'o', 'u', 'de', 'del', 'al', 'en', 
    'con', 'por', 'para', 'a', 'ante', 'cabe', 'con', 'contra', 'de', 'en', 
    'entre',  'para', 'por', 'sin', 'so', 'tras', 'o', 
    'pero', 'aunque', 'si', 'qué',  'su',
    'sus', 'mi', 'mis', 'tu', 'tus',  'es', 'son',
    'están', 'fue',  'era', 'eran', 'hay', 'ha', 'han', 'que', 'de', 'como'
}

# --- Lógica de Modelo y Carpeta ---
MODEL_NAME = 'paraphrase-multilingual-MiniLM-L12-v2' # Un modelo ligero y eficiente para embeddings en español.
model = None
current_video_folder = "guaicaipuro" # Carpeta de videos por defecto 

def set_video_folder(folder_name):
    """Establece la carpeta de videos actual."""
    global current_video_folder
    current_video_folder = folder_name 
    print(f"Carpeta de videos cambiada a: {current_video_folder}") 

# def load_model():
    # """Carga el modelo Sentence Transformer globalmente."""
    # global model
    # if model is None:
        # print(f"Cargando modelo Sentence Transformer: {MODEL_NAME}...")
        # try:
            # model = SentenceTransformer(MODEL_NAME)
            # print("Modelo cargado exitosamente.")
        # except Exception as e:
            # print(f"Error al cargar el modelo Sentence Transformer: {e}")
            # print("Asegúrate de tener conexión a internet para descargarlo la primera vez o descarga manualmente.")
            # sys.exit(1)

def load_data_from_db():
    """
    Carga todas las preguntas y respuestas desde la base de datos 
    y elimina cualquier lógica de embeddings.
    """
    global preguntas_preestablecidas_db, respuestas_texto_db, respuestas_detalladas_db
    preguntas_preestablecidas_db = {}
    respuestas_texto_db = {}
    respuestas_detalladas_db = {}
    
    # NOTA: Asegúrate de que tu `fetch_all_data` en database_repository 
    # solo devuelva los campos que necesitas (categoria, id, palabras_clave_str, nombre_video, respuesta_en_texto).
    # Se espera (categoria, id, palabras_clave_str, nombre_video, respuesta_en_texto)
    rows = fetch_all_data() 
    
    if not rows:
        print("Advertencia: No se encontraron datos en la base de datos.")
        return

    for row in rows:
        # Se asume el siguiente orden de retorno de la DB
        categoria, id, palabras_clave_str, nombre_video, respuesta_en_texto = row 
        
        try:
            # Asegura que palabras_clave sea una lista
            palabras_clave_list = json.loads(palabras_clave_str)
            if not isinstance(palabras_clave_list, list):
                palabras_clave_list = [palabras_clave_str]
        except json.JSONDecodeError:
            palabras_clave_list = [palabras_clave_str]

        # Llenar estructuras de datos globales, asegurando la inicialización de la categoría
        if categoria not in preguntas_preestablecidas_db:
            preguntas_preestablecidas_db[categoria] = {}
        if categoria not in respuestas_texto_db:
             respuestas_texto_db[categoria] = {}
        if categoria not in respuestas_detalladas_db:
             respuestas_detalladas_db[categoria] = {}

        # Almacenar los datos
        respuestas_texto_db[categoria][id] = respuesta_en_texto  
        preguntas_preestablecidas_db[categoria][id] = palabras_clave_list 
        respuestas_detalladas_db[categoria][id] = nombre_video

    print("Datos cargados desde la base de datos para búsqueda por palabras clave.") 

def get_base_path():
    """Obtiene la ruta base del ejecutable o del script."""
    if getattr(sys, 'frozen', False):
        return sys._MEIPASS
    else:
        return os.path.abspath(os.path.dirname(__file__))

# --- Funciones de Búsqueda y Respuesta (Lógica de Negocio) ---

def encontrar_categoria_por_similitud_mejorada(pregunta_usuario, threshold=1.2):
    """
    Encuentra la categoría y subcategoría más relevante usando 
    solamente el sistema de puntuación por coincidencia de palabras clave.
    """
            
    # 1. Preprocesamiento de la pregunta del usuario
    # Limpiar y normalizar la pregunta 
    #print(respuestas_texto_db)
    pregunta_usuario_sin_acentos = remove_accents(pregunta_usuario)
    pregunta_usuario_lower = pregunta_usuario_sin_acentos.lower()
    
    # Crear un conjunto de palabras limpias para la coincidencia rápida
    palabras_pregunta_usuario_limpias = {
        p for p in pregunta_usuario_lower.split() if p not in STOP_WORDS_ES and len(p) > 1
    } 
    
    candidatos = [] 

    if not preguntas_preestablecidas_db:
        print("DEBUG: La base de datos de preguntas preestablecidas está vacía.")
        return None, None

    # Iterar sobre todos los videos cargados
    for categoria, subcategorias in preguntas_preestablecidas_db.items():
        for subcategoria, palabras_clave_list in subcategorias.items():
            
            keyword_score = 0
            palabras_pregunta_puntuadas = set()  
            # Recorrer TODAS las palabras clave registradas para este video
            for palabra_clave_item in palabras_clave_list: 
                palabra_clave_lower = remove_accents(palabra_clave_item.lower())
                
                # Coincidencia 1: Refuerzo por coincidencia exacta de la frase clave
                if palabra_clave_lower in pregunta_usuario_lower:
                    # Asignar un buen peso por coincidencia de frase completa (ej. 1 punto por palabra)
                    keyword_score += len(palabra_clave_lower.split()) * 1.5
                
                # Coincidencia 2: Puntuación por palabras individuales
                set_palabras_claves_separadas = {
                    p for p in palabra_clave_lower.split() if p not in STOP_WORDS_ES and len(p) > 1
                }

                for palabra_clave in set_palabras_claves_separadas:
                    if palabra_clave in palabras_pregunta_usuario_limpias:
                        if palabra_clave not in palabras_pregunta_puntuadas:
                            # Peso ajustado a 0.5
                            keyword_score += 0.5 
                            palabras_pregunta_puntuadas.add(palabra_clave)
            
            # Añadir el texto de la respuesta para el cálculo de puntuación (si es necesario)
            respuesta_texto = respuestas_texto_db.get(categoria, {}).get(subcategoria, "") 
            respuesta_texto_lower = respuesta_texto
            
            # Coincidencia 3: Puntuación extra si coincide con palabras en el texto del video (la nueva columna)
            if respuesta_texto:
                # Se limpia el texto de la respuesta (solo una vez por registro)
                palabras_respuesta_limpias = {
                    p for p in respuesta_texto_lower.lower().split() if p not in STOP_WORDS_ES and len(p) > 1
                }
                # Contar cuántas palabras de la pregunta coinciden con el texto del video
                for palabra_clave in palabras_respuesta_limpias:
                    palabra_en_respuesta = remove_accents(palabra_clave) 
                    if palabra_en_respuesta in palabras_pregunta_usuario_limpias: 
                        # Asignar peso por palabra individual que coincide (ej. 0.5 puntos)
                        keyword_score += 0.2

            # El score final es la suma de los puntos obtenidos
            score_final = keyword_score 
            if score_final > threshold: 
                candidatos.append({
                    "categoria": categoria,
                    "subcategoria": subcategoria, 
                    "score": score_final,
                })

    # Ordenar candidatos por la puntuación más alta
    candidatos_ordenados = sorted(candidatos, key=lambda x: x["score"], reverse=True) 
    if candidatos_ordenados:
        print(candidatos_ordenados[0:4])
        mejor_candidato = candidatos_ordenados[0] 
        print(f"DEBUG: Mejor coincidencia final (Keyword): {mejor_candidato['categoria']}-{mejor_candidato['subcategoria']} con puntuación: {mejor_candidato['score']:.2f}")
        return mejor_candidato["categoria"], mejor_candidato["subcategoria"]
    else:
        print("DEBUG: No se encontraron coincidencias significativas.")
        return None, None


def construir_ruta_video(nombre_archivo):
    """Construye la ruta completa del archivo de video basado en el nombre del archivo."""
    base_path = get_base_path() 
    print(current_video_folder)
    video_folder = os.path.join(base_path, current_video_folder)
    return os.path.join(video_folder, nombre_archivo) 

def obtener_ruta_video(categoria, subcategoria):
    """
    Obtiene la ruta del video correspondiente a una categoría y subcategoría.
    Si no se encuentra, devuelve una ruta predeterminada.
    """
    try:
        nombre_archivo = respuestas_detalladas_db[categoria][subcategoria]
        ruta_completa = construir_ruta_video(nombre_archivo)
        if os.path.exists(ruta_completa):
            return ruta_completa
        else:
            print(f"Advertencia: El archivo '{ruta_completa}' no existe. Usando video predeterminado.")
            return construir_ruta_video("sinrespuesta.mp4")
    except KeyError:
        return construir_ruta_video("sinrespuesta.mp4") 
    
def respuesta_inteligente(pregunta_usuario):
    """
    Función principal para obtener una respuesta (ruta de video).
    """ 
    # Primero, intentamos buscar palabras clave exactas para comandos especiales (cerrar, pagina)
    if "cerrar interfaz" in pregunta_usuario.lower():
        return 'cerrar'
    else:
        # Luego, usamos la similitud semántica mejorada para preguntas generales
        
        resultado_busqueda = encontrar_categoria_por_similitud_mejorada(pregunta_usuario, threshold=0.4) 
        print(f"DEBUG: Resultado de encontrar_categoria_por_similitud_mejorada: {resultado_busqueda}")

        categoria, subcategoria = resultado_busqueda

        if categoria == 'tasa_dolar': 
            return categoria
        elif categoria and subcategoria:
            return obtener_ruta_video(categoria, subcategoria)          
        else:
            BASE_DIR = os.path.dirname(os.path.abspath(__file__))
            SIN_RESPUESTA_VIDEO = os.path.join(BASE_DIR, "videos", "sinrespuesta.mp4")
            return SIN_RESPUESTA_VIDEO

def remove_accents(input_str):
    """
    Elimina los acentos de una cadena de texto.
    """
    nfkd_form = unicodedata.normalize('NFKD', input_str)
    # Combina los caracteres base con los diacríticos y luego los elimina
    # Solo conserva los caracteres ASCII
    return "".join([c for c in nfkd_form if not unicodedata.combining(c)])

# --- Inicialización al cargar el módulo ---
init_db() # Llama a la función de inicialización del repositorio seleccionado
#load_model() # Cargar el modelo al inicio
load_data_from_db() # Cargar los datos y embeddings de la DB

# Ejemplo de cómo poblar la base de datos si está vacía o añadir nuevos datos
if not preguntas_preestablecidas_db:
    print("La base de datos está vacía. Añadiendo algunos datos de ejemplo con embeddings.")

