import spacy
from spacy.matcher import Matcher
import re
import db_conocimiento 
#from pruebas import db_conocimiento
import Levenshtein
from math import log

def get_fuzzy_score(s1, s2):
    """
    Calcula una puntuación de similitud entre 0 y 100 usando el ratio de Levenshtein.
    """
    if not s1 or not s2: return 0
    
    # La función Levenshtein.ratio() devuelve un valor entre 0.0 y 1.0.
    ratio = Levenshtein.ratio(s1, s2)
    
    # Multiplicamos por 100 para obtener un porcentaje entero.
    return int(ratio * 100)


# ==============================================================================
# 0. CONFIGURACIÓN Y UTILIDADES GLOBALES (Cargadas desde db_conocimiento)
# ==============================================================================

# Variables y estructuras de conocimiento cargadas al inicio 
DB_NAME = db_conocimiento.DB_NAME
NORMALIZED_DB = {}              # {Categoría: {sorted_names, alias_to_canonical}}
CANONICAL_TO_CATEGORY_MAP = {}  # {Canónico Original: Categoría}
RESPONSE_INFO_MAP = {}          # {Canónico Original: Respuesta}
normalize_text = db_conocimiento.normalize_text # Función de normalización

# Lista de palabras clave y prefijos (se mantienen en el clasificador)
PLACE_KEYWORDS = ["plaza", "casa", "avenida", "monumento", "parque", "museo", "edificio"]
PLACE_PREFIXES = ["la ", "el ", "los ", "las ", "del ", "de la ", "en la ", "a la ", "y la "]

# Umbral de similitud para la búsqueda aproximada (ej: 80% o más)
FUZZY_THRESHOLD = 65

# ------------------------------------------------------------------------------
# 1. CARGA DEL MODELO Y DEFINICIÓN DE PATRONES
# ------------------------------------------------------------------------------

nlp = spacy.load("es_core_news_sm")
matcher = Matcher(nlp.vocab)

# --- Patrones de Intención ---

# PATRÓN 1: Preguntas sobre Personas (Quien es...)
pattern_persona_1 = [{"LOWER": "quien"}, {"LOWER": {"IN": ["es","fue","era"]}}] 
pattern_persona_2 = [{"LOWER": "quien"}] 
pattern_persona_3 = [{"LOWER": "dame"}, {"LOWER": "la"}, {"LOWER": "biografia"}, {"LOWER": "de"}]
matcher.add("INTENT_PERSONA", [pattern_persona_1, pattern_persona_2, pattern_persona_3])

# PATRON 2: preguntas sobre cultura
pattern_cult_1 = [{"LOWER": "cual"}, {"LOWER": "es"}]
pattern_cult_4 = [{'LOWER': 'tradición'}]
matcher.add("INTENT_CULTURA", [pattern_cult_1,  ]) 

# PATRÓN 2: Preguntas sobre Lugares/Cosas (Cual es, Donde esta...)
pattern_lugar_1 = [{"LOWER": "donde"}, {"LOWER": {"IN": ["queda","esta"]}}] 
pattern_lugar_2 = [{'LOWER': {'IN': ['ubicacion', 'localizacion']}}]
matcher.add("INTENT_LUGAR", [pattern_lugar_1, pattern_lugar_2]) 

pattern_hist_1 = [{'LOWER': 'cuando'}, {'POS': {'IN': ['VERB', 'AUX', ""]}}]  
pattern_hist_3 = [{'LOWER': 'fecha'}] 
matcher.add("INTENT_HISTORIA", [pattern_hist_1])

# PATRÓN 4: Preguntas Ambigua (Háblame de...)
pattern_ambiguo_1 = [{"LOWER": "hablame"}, {"LOWER": "de"}]
pattern_ambiguo_2 = [{"LOWER": "hablame"}, {"LOWER": "sobre"}]
pattern_ambiguo_3 = [{"LOWER": "que"}, {"LOWER": "sabes"}, {"LOWER": {"IN": ["de", "sobre"]}}]
pattern_ambiguo_4 = [{"LOWER": "que"}, {'POS': {'IN': ['VERB', 'AUX']}}]
pattern_ambiguo_5 = [{"LOWER": "cuentame"},{"LOWER": "sobre"}] 
pattern_ambiguo_6 = [{'LOWER': 'como'}, {'POS': {'IN': ['VERB', 'AUX']}}]
matcher.add("INTENT_AMBIGUO", [pattern_ambiguo_1, pattern_ambiguo_2, pattern_ambiguo_3, pattern_ambiguo_4, pattern_ambiguo_5, pattern_ambiguo_6])

# ------------------------------------------------------------------------------
# 2. FUNCIÓN DE BÚSQUEDA Y CLASIFICACIÓN
# ------------------------------------------------------------------------------

def _search_entity_in_category(category, candidate_entity):
    """
    Busca una entidad específica dentro de una categoría.
    Ahora devuelve la ENTIDAD CANÓNICA ORIGINAL y su MEJOR SCORE, o (None, 0).
    """
    db_structure = NORMALIZED_DB.get(category)
    if not db_structure:
        print(f"DEBUG: La categoría '{category}' no se encuentra en NORMALIZED_DB.")
        return None, 0

    sorted_normalized_names = db_structure["sorted_names"]
    alias_to_canonical = db_structure["alias_to_canonical"]

    # Normalizar la entrada del usuario UNA SOLA VEZ
    normalized_candidate = normalize_text(candidate_entity)
    print(f"DEBUG: Buscando '{normalized_candidate}' en la categoría '{category}'...")

    normalized_place_prefixes = [normalize_text(p) for p in PLACE_PREFIXES]
    
    best_match_normalized = None
    best_score = FUZZY_THRESHOLD # Inicializamos en el umbral

    # ========================================================================
    # PASO A & B: Búsqueda Exacta/Prefijos/Aproximada (Consolidado)
    # Se calcula la similitud con TODOS los alias y se guarda el mejor puntaje.
    # ========================================================================
    for entity_name_normalized in sorted_normalized_names:

        # 1. Búsqueda de coincidencia EXACATA (por palabra completa) y con Prefijos
        current_score = get_fuzzy_score(normalized_candidate, entity_name_normalized)
        match_found = False

        # Comprobación de Coincidencia EXACATA (Score 100)
        if current_score == 100:
            match_found = True
            
        # Comprobación de Prefijos (si es LUGARES)
        elif category.upper() == "LUGARES":
            for prefix_normalized in normalized_place_prefixes:
                prefixed_match = prefix_normalized + entity_name_normalized
                if prefixed_match in normalized_candidate:
                    current_score = get_fuzzy_score(normalized_candidate, prefixed_match) # Recalcular score para el prefijo
                    match_found = True
                    break
        
        # 2. Búsqueda Aproximada (Si la puntuación es mejor que la actual)
        if match_found or current_score > best_score:
            best_score = current_score
            best_match_normalized = entity_name_normalized
            
            if best_score == 100:
                 break # Coincidencia perfecta, no hay necesidad de seguir buscando

    # ========================================================================
    # PASO C: Uso del Resultado de Búsqueda (Si el score supera el umbral)
    # ========================================================================
    if best_match_normalized and best_score > FUZZY_THRESHOLD:
        canonical_entity = alias_to_canonical.get(best_match_normalized)
        print(f"DEBUG: Retornando canónico (Mejor Score {best_score}): {canonical_entity}")
        # Retornamos la entidad y el score para que classify_and_extract decida
        return canonical_entity, best_score

    # Si no se encontró coincidencia por encima del umbral (incluyendo Fallback Parcial removido para limpieza)
    print(f"DEBUG: No se encontró coincidencia sobre el umbral ({FUZZY_THRESHOLD}) en '{category}'.")
    return None, 0 # Devolvemos (None, 0) si no hay un buen match


def classify_and_extract(text):
    """
    Clasifica la intención, extrae la entidad, y resuelve la ambigüedad buscando 
    el mejor score de similitud en todas las categorías.
    """
    # --- DEBUG: Comprobación de integridad de datos ---
    if not NORMALIZED_DB:
        return {
            "status": "FAILURE",
            "category": None,
            "entity_found": None,
            "response": f"ERROR FATAL: La base de conocimiento (NORMALIZED_DB) está vacía. Revise el módulo db_conocimiento.py para ver si los datos se cargaron correctamente desde la DB."
        }
    pregunta = normalize_text(text)
    doc = nlp(pregunta)
    matches = matcher(doc)

    # Estructura del resultado a devolver
    result = {
        "status": "FAILURE",
        "category": None,
        "entity_found": None,
        "response": "Lo siento, no puedo identificar la intención o la entidad en tu pregunta."
    }

    # 1. Clasificación de la Intención
    if not matches:
        return result

    match_id, start, end = matches[0]
    intent = nlp.vocab.strings[match_id]
    start_index = end # La entidad candidata comienza después del patrón

    # 2. Extracción de la Entidad Candidata (toda la cola de la pregunta)
    candidate_entity = doc[start_index:].text.strip()
    
    print(f"DEBUG: Intención detectada: {intent}")
    print(f"DEBUG: Entidad Candidata Extraída: '{candidate_entity}'")

    found_entity = None
    db_category = None
    best_overall_score = 0
    best_overall_entity = None

    # 3. Definición de Categorías de Búsqueda
    search_categories = []
    if intent == "INTENT_PERSONA":
        search_categories = ["personaje"]
    elif intent == "INTENT_LUGAR":
        search_categories = ["lugares"]
    elif intent == "INTENT_CULTURA":
        search_categories = ["cultura"]
    elif intent == "INTENT_HISTORIA":
        search_categories = ["historia"]
    elif intent == "INTENT_AMBIGUO":

        # Lógica de Priorización de Ambigüedad (para el orden de búsqueda, pero no para la detención)
        default_search_categories = ["personaje", "cultura","historia" , "lugares"] # Orden por defecto
        normalized_candidate = normalize_text(candidate_entity)
        candidate_tokens = normalized_candidate.split()
        has_place_keyword = any(normalize_text(keyword) in candidate_tokens for keyword in PLACE_KEYWORDS)

        if has_place_keyword:
            search_categories = ["lugares", "personaje", "cultura", "historia"]
        else:
            search_categories = default_search_categories
        
        print(f"DEBUG: Búsqueda Ambigua - Orden de chequeo: {search_categories}")
    else:
        result["response"] = f"Intención clasificada como {intent}, pero la categoría de búsqueda no está definida."
        return result


    # 4. Búsqueda y Comparación de Scores (CRÍTICO para la ambigüedad)
    for category in search_categories:
        # _search_entity_in_category ahora devuelve (entidad, score)
        current_entity, current_score = _search_entity_in_category(category, candidate_entity)
        
        # Si encontramos una entidad y tiene una MEJOR puntuación que la actual:
        if current_entity and current_score > best_overall_score:
            best_overall_score = current_score
            best_overall_entity = current_entity
            db_category = category
            
            # OPTIMIZACIÓN: Si encontramos una coincidencia EXACATA (100%), detenemos la búsqueda inmediatamente.
            if best_overall_score == 100:
                print(f"DEBUG: Coincidencia Perfecta (Score 100) encontrada en categoría '{category}'. Deteniendo la búsqueda.")
                break

    found_entity = best_overall_entity


    # 5. Asignación de Entidad Canónica y Respuesta
    if found_entity:
        # found_entity es el nombre canónico original (con acentos)
        canonical_entity = found_entity

        result["status"] = "SUCCESS"
        result["category"] = db_category
        result["entity_found"] = canonical_entity

        # La respuesta se busca en el mapa pre-cargado
        response_info = RESPONSE_INFO_MAP.get(canonical_entity)

        if response_info:
            result["response"] = response_info
        else:
            result["response"] = f"Encontré la entidad '{canonical_entity}', pero su información no está en el mapa de respuestas cargado."
    else:
        # Si la intención era ambigua y no se encontró en ninguna categoría
        result["response"] = f"No encontré una entidad coincidente para '{candidate_entity}' en las categorías disponibles."

    return result["response"]

# ------------------------------------------------------------------------------
# 3. INICIALIZACIÓN Y PRUEBAS
# ------------------------------------------------------------------------------

# 1. Cargar datos de conocimiento desde el gestor de DB
print(f"Iniciando carga de datos de conocimiento desde '{DB_NAME}'...")
# Se asume que db_conocimiento proporciona datos de prueba si no hay una DB real
# Usamos un dummy de carga de datos para que el script pueda ejecutarse
try:
    NORMALIZED_DB, CANONICAL_TO_CATEGORY_MAP, RESPONSE_INFO_MAP, _ = db_conocimiento.load_knowledge_data()
except AttributeError:
    # Si db_conocimiento no tiene la función, usamos datos dummy para la prueba
    print("ADVERTENCIA: Usando datos dummy para la base de conocimiento.")


# --- Pruebas de la nueva estructura de Mapeo de Alias y Acentos con Búsqueda Aproximada ---

print("\n--- Pruebas de Búsqueda Aproximada (Fuzzy Matching) ---")

# Caso de uso: Transcripción imprecisa
pregunta_imprecisa = "hablame sobre el tequeño" # grim en lugar de griman
pregunta_imprecisa_2 = "Quien era francisco espjo" # plasa en lugar de plaza
pregunta_imprecisa_3 = "dame la biografia de simon boliar" # boliar en lugar de bolivar

#1. Prueba de "david grim" -> "David Griman"
resultado_fuzzy_1 = classify_and_extract(pregunta_imprecisa)
#print(f"\nPregunta: '{pregunta_imprecisa}'")
##print(f"  ✅ Entidad Canónica: {resultado_fuzzy_1['entity_found']} ")
print(f"  ✅ Respuesta: {resultado_fuzzy_1}")
