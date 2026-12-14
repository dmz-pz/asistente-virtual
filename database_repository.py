import os
import configparser

# --- Constante de Archivo de Configuración ---
CONFIG_FILE = os.path.join(os.path.dirname(__file__), 'config.ini')

# --- Función de Carga de Configuración ---

def get_db_type_from_config():
    """Lee el tipo de DB ('mysql' o 'sqlite') desde el archivo de configuración."""
    config = configparser.ConfigParser()
    
    if not os.path.exists(CONFIG_FILE):
        print(f"ADVERTENCIA: Archivo de configuración {CONFIG_FILE} no encontrado. Usando SQLite por defecto.")
        return 'sqlite'
    
    config.read(CONFIG_FILE)
    
    if 'database' in config and 'db_type' in config['database']:
        return config['database']['db_type'].lower()
    
    print("ADVERTENCIA: La sección [database] o la clave 'db_type' faltan en config.ini. Usando SQLite por defecto.")
    return 'sqlite'

# Determinar el tipo de DB a usar
DB_TYPE = get_db_type_from_config()

# --- Importar Implementación Específica ---

if DB_TYPE == 'mysql':
    try:
        # Importar todas las funciones del repositorio de MySQL
        from mysql_repository import (
            get_db_connection, init_db, fetch_all_data, 
            insert_response, update_response
        )
        print(f"INFO: Conexión configurada para usar el Repositorio MySQL. (Configuración: {CONFIG_FILE})")
    except ImportError as e:
        print(f"ERROR: No se pudo cargar el repositorio MySQL. ¿Instaló 'mysql-connector-python'? Detalles: {e}")
        raise e
        
elif DB_TYPE == 'sqlite':
    try:
        # Importar todas las funciones del repositorio de SQLite (asumiendo archivo sqlite_implementation.py)
        # NOTA: Debes asegurar que existe un módulo llamado 'sqlite_implementation.py' 
        # con las mismas funciones.
        from sqlite_implementation import (
            get_db_connection, init_db, fetch_all_data, 
            insert_response, update_response
        )
        print(f"INFO: Conexión configurada para usar el Repositorio SQLite. (Configuración: {CONFIG_FILE})")
    except ImportError as e:
        print(f"ERROR: No se pudo cargar la implementación SQLite (sqlite_implementation.py). Detalles: {e}")
        raise e
        
else:
    raise ValueError(f"Tipo de base de datos no soportado: '{DB_TYPE}'. Revise la clave 'db_type' en config.ini.")


# --- Exportar Funciones Públicas ---
# Al exportar estas funciones, cualquier otro módulo solo necesita importar desde 'data_repository' 
# sin preocuparse por la DB subyacente.
__all__ = [
    'get_db_connection', 
    'init_db', 
    'fetch_all_data', 
    'insert_response', 
    'update_response'
]
