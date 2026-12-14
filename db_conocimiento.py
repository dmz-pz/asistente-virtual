import sqlite3
import json
import unicodedata
import re

# ==============================================================================
# 0. CONFIGURACIÓN Y UTILIDADES
# ==============================================================================

DB_NAME = 'asistente_virtual.db'
TABLE_NAME = 'conocimiento'

def normalize_text(text):
    """
    Convierte el texto a minúsculas y elimina los acentos y otros signos diacríticos.
    Ejemplo: 'Simón Bolívar' -> 'simon bolivar'
    """
    normalized = unicodedata.normalize('NFD', text.lower())
    # Filtra caracteres diacríticos (Mn)
    return ''.join(c for c in normalized if unicodedata.category(c) != 'Mn')

# --- DATOS INICIALES (para poblar la DB la primera vez) ---
INITIAL_DATABASE = {
    "PERSONAS": {
        "Simón Bolívar": ["El Libertador", "Bolivar"],
        "Francisco Espejo": ["Espejo"],
        "Francisco de Miranda": ["Miranda", "el Precursor"]
    },
    "LUGARES": {
        "Plaza Bolívar": ["la Plaza", "Plaza de Carrizal"],
        "Casa Natal del Libertador": ["Casa Natal", "Museo de la Casa Natal"]
    },
    "AUTORIDAD": {
        "Alcalde de Carrizal": ["Farith Fraija", "El Alcalde", "burgomaestre"],
        "Presidente del Concejo Municipal": ["Jorge Luis", "Presidente Concejo Carrizal"]
    }
}

INITIAL_INFO_RESPONSES = {
    "Simón Bolívar": "El Libertador Simón Bolívar (1783-1830) fue un militar y político venezolano, fundador de las repúblicas de la Gran Colombia y Bolivia.",
    "Francisco Espejo": "Francisco Espejo (1758-1814) fue un abogado y político venezolano, mártir de la independencia.",
    "Francisco de Miranda": "Francisco de Miranda (1750-1816) fue un político, militar, diplomático, escritor, humanista e ideólogo venezolano, considerado el precursor de la independencia americana.",
    "Plaza Bolívar": "La Plaza Bolívar es la plaza principal de Caracas y está ubicada en el centro histórico de la ciudad.",
    "Casa Natal del Libertador": "La Casa Natal es un museo que recrea el ambiente de una familia de la época, donde nació el Libertador.",
    "Alcalde de Carrizal": "El Alcalde actual del Municipio Carrizal es Farith Fraija. Su gestión se centra en la mejora de la infraestructura local.",
    "Presidente del Concejo Municipal": "El Presidente del Concejo Municipal es Jorge Luis, quien lidera las sesiones legislativas de Carrizal."
}


# ==============================================================================
# 1. MANEJO DE BASE DE DATOS SQLITE
# ==============================================================================

def populate_database_initial_data(conn):
    """Inserta los datos hardcodeados en la tabla de conocimiento."""
    cursor = conn.cursor()
    data_to_insert = []

    for categoria, entidades in INITIAL_DATABASE.items():
        for entidad, aliases in entidades.items():
            respuesta = INITIAL_INFO_RESPONSES.get(entidad, "Información no disponible.")
            # Serializar la lista de aliases a JSON string
            # Esto siempre produce un JSON válido (ej: "[]" o '["Alias"]')
            alias_json = json.dumps(aliases) if aliases else None
            data_to_insert.append((categoria, entidad, alias_json, respuesta))

    insert_query = f"INSERT INTO {TABLE_NAME} (categoria, entidad, alias, respuesta) VALUES (?, ?, ?, ?)"
    cursor.executemany(insert_query, data_to_insert)
    conn.commit()
    print(f"Se insertaron {len(data_to_insert)} registros iniciales en '{TABLE_NAME}'.")

def setup_database():
    """Conecta a la DB, crea la tabla si no existe, la inicializa y devuelve la conexión."""
    conn = None
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()

        # Crear la tabla conocimiento si no existe
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                categoria TEXT NOT NULL,
                entidad TEXT NOT NULL, -- Nombre Canónico
                alias TEXT,            -- JSON string de lista de aliases
                respuesta TEXT
            )
        """)
        conn.commit()

        # Verificar si la tabla está vacía para poblarla
        cursor.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}")
        if cursor.fetchone()[0] == 0:
            print(f"La tabla '{TABLE_NAME}' está vacía. POBRANDO con datos iniciales...")
            populate_database_initial_data(conn)
        else:
            print(f"La base de datos '{DB_NAME}' ya contiene datos.")

        return conn

    except sqlite3.Error as e:
        print(f"Error de SQLite al configurar la base de datos: {e}")
        return None


def load_data_from_db(conn):
    """Carga todos los datos de conocimiento desde la DB usando una conexión existente."""
    data = []
    try:
        cursor = conn.cursor()
        cursor.execute(f"SELECT categoria, entidad, alias, respuesta FROM {TABLE_NAME}")
        rows = cursor.fetchall()

        # Procesar los datos cargados
        for categoria, entidad, alias_json, respuesta in rows:
            aliases = []
            
            # alias_json puede ser None (SQL NULL) o una cadena JSON.
            if alias_json and isinstance(alias_json, str):
                try:
                    # Intenta decodificar el JSON
                    aliases = json.loads(alias_json)
                    
                    # Opcional: Asegurarse de que el resultado sea una lista
                    if not isinstance(aliases, list):
                        print(f"Advertencia (DB): Alias para '{entidad}' decodificado como tipo incorrecto ({type(aliases)}). Usando lista vacía.")
                        aliases = []
                except json.JSONDecodeError as e:
                    # Captura el error de JSON mal formado (e.g., "NULL", "") que causa la falla
                    print(f"Error (DB): JSONDecodeError para entidad '{entidad}' (valor: '{alias_json}'). {e}. Usando lista vacía.")
                    aliases = []
            
            # Si alias_json es None o no es string, 'aliases' permanece como []
            
            data.append({
                "categoria": categoria,
                "entidad": entidad, # Canónico original
                "aliases": aliases,
                "respuesta": respuesta
            })
    except sqlite3.Error as e:
        print(f"Error de SQLite al cargar datos: {e}")
    except Exception as e:
        print(f"Error inesperado durante la carga de datos: {e}")
    return data

# ==============================================================================
# 2. PREPARACIÓN DE LA ESTRUCTURA DE BÚSQUEDA PARA EL CLASIFICADOR
# ==============================================================================

def load_knowledge_data():
    """
    Función principal llamada por el módulo clasificacion.py.
    Asegura la DB, carga los datos y los prepara en estructuras optimizadas.

    Retorna: NORMALIZED_DB, CANONICAL_TO_CATEGORY_MAP, RESPONSE_INFO_MAP, normalize_text
    """
    conn = setup_database()
    if not conn:
        # Retornar estructuras vacías y la función de normalización
        return {}, {}, {}, normalize_text

    db_data = load_data_from_db(conn)
    conn.close()

    # Estructuras a retornar
    NORMALIZED_DB = {}
    CANONICAL_TO_CATEGORY_MAP = {} # Mapeo de Canónico Original -> Categoría
    RESPONSE_INFO_MAP = {}         # Mapeo de Canónico Original -> Respuesta
    alias_to_canonical_map = {}    # Mapa interno: Normalizado -> Canónico Original

    # Estructuras temporales para construir NORMALIZED_DB
    temp_category_map = {}

    # 1. Poblar los mapas y preparar para la normalización
    for item in db_data:
        categoria = item["categoria"]
        canonical = item["entidad"]
        aliases = item["aliases"]

        # Guardar respuesta y categoría para el canónico original
        RESPONSE_INFO_MAP[canonical] = item["respuesta"]
        CANONICAL_TO_CATEGORY_MAP[canonical] = categoria

        if categoria not in temp_category_map:
            temp_category_map[categoria] = []

        # A. Normalizar el Canónico para la búsqueda y mapeo
        normalized_canonical = normalize_text(canonical)
        alias_to_canonical_map[normalized_canonical] = canonical
        temp_category_map[categoria].append(normalized_canonical)

        # B. Normalizar los Aliases para la búsqueda y mapeo
        for alias in aliases:
            normalized_alias = normalize_text(alias)
            alias_to_canonical_map[normalized_alias] = canonical
            temp_category_map[categoria].append(normalized_alias)

    # 2. Finalizar la estructura de NORMALIZED_DB
    for category, normalized_names in temp_category_map.items():
        # Eliminar duplicados y ordenar de más largo a más corto (prioridad en coincidencia)
        unique_sorted_names = sorted(list(set(normalized_names)), key=len, reverse=True)

        # Almacenar en la estructura final, incluyendo el mapa global de alias
        NORMALIZED_DB[category] = {
            "sorted_names": unique_sorted_names,
            "alias_to_canonical": alias_to_canonical_map
        }

    print("Datos de conocimiento cargados y normalizados.")
    return NORMALIZED_DB, CANONICAL_TO_CATEGORY_MAP, RESPONSE_INFO_MAP, normalize_text