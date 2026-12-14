import mysql.connector
from mysql.connector import Error as MySQLError
import os
import json
import configparser
from typing import Dict, Any

# --- Carga de Configuración ---

# Ruta del archivo de configuración (se asume que está en el mismo directorio)
CONFIG_FILE = os.path.join(os.path.dirname(__file__), 'config.ini')

def load_mysql_config() -> Dict[str, str]:
    """Carga los parámetros de la base de datos MySQL desde config.ini."""
    config = configparser.ConfigParser()
    
    if not os.path.exists(CONFIG_FILE):
        print(f"ERROR: Archivo de configuración no encontrado en {CONFIG_FILE}. Usando valores por defecto.")
        return {
            'host': 'localhost', 'database': 'indio_db', 
            'user': 'root', 'password': 'password', 
            'blob_type': 'LONGBLOB'
        }

    config.read(CONFIG_FILE)
    
    if 'mysql' not in config:
        print("ERROR: La sección [mysql] no se encontró en config.ini. Usando valores por defecto.")
        return {
            'host': 'localhost', 'database': 'indio_db', 
            'user': 'root', 'password': 'password', 
            'blob_type': 'LONGBLOB'
        }

    mysql_config = dict(config.items('mysql'))
    
    # Asegurar que 'blob_type' esté presente
    if 'blob_type' not in mysql_config:
        mysql_config['blob_type'] = 'LONGBLOB' 

    return mysql_config

# Cargar la configuración de MySQL al inicio del módulo
DB_CONFIG = load_mysql_config()
MYSQL_BLOB_TYPE = DB_CONFIG.get('blob_type')

# --- Funciones de Repositorio MySQL ---

def get_db_connection():
    """Establece una conexión con la base de datos MySQL usando la configuración cargada."""
    try:
        conn = mysql.connector.connect(
            host=DB_CONFIG['host'],
            database=DB_CONFIG['database'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'], 
            port= DB_CONFIG['port'], 
            charset= DB_CONFIG['charset']
        ) 
        return conn
    except MySQLError as err:
        print(f"Error de conexión a MySQL: {err}. Asegúrese de que el servidor MySQL está corriendo y los datos en config.ini son correctos.")
        return None

def init_db():
    """Inicializa la base de datos y crea la tabla 'info_indio' si no existe."""
    conn = get_db_connection()
    if conn is None:
        return False
    try:
        cursor = conn.cursor()
        cursor.execute(f'''
            CREATE TABLE IF NOT EXISTS videos_data (
                id INT AUTO_INCREMENT PRIMARY KEY,
                categoria VARCHAR(255) NOT NULL,
                subcategoria VARCHAR(255) NOT NULL,
                palabras_clave TEXT NOT NULL,
                nombre_video VARCHAR(255) NOT NULL,
                embedding {MYSQL_BLOB_TYPE},
                UNIQUE KEY unique_cat_sub (categoria, subcategoria)
            );
        ''')
        conn.commit()
        print("Base de datos MySQL inicializada.")
        return True
    except MySQLError as err:
        print(f"Error al crear la tabla (MySQL): {err}")
        return False
    finally:
        if conn and conn.is_connected():
            conn.close()

def fetch_all_data():
    """Obtiene todos los datos de la base de datos (MySQL)."""
    conn = get_db_connection()
    if conn is None:
        return []
    try:
        cursor = conn.cursor()
        cursor.execute('SELECT categoria, id, palabras_clave, nombre_video FROM videos_data')
        rows = cursor.fetchall()
        return rows
    except MySQLError as err:
        print(f"Error al consultar la base de datos (MySQL): {err}")
        return []
    finally:
        if conn and conn.is_connected():
            conn.close()

def insert_response(categoria, subcategoria, palabras_clave_str, nombre_video, embedding_bytes):
    """Agrega una nueva entrada a la base de datos (MySQL)."""
    conn = get_db_connection()
    if conn is None:
        return False
    try:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO info_indio (categoria, subcategoria, palabras_clave, nombre_video, embedding)
            VALUES (%s, %s, %s, %s, %s)
        ''', (categoria, subcategoria, palabras_clave_str, nombre_video, embedding_bytes))
        conn.commit()
        print(f"Entrada '{subcategoria}' agregada a la base de datos con embedding (MySQL).")
        return True
    except MySQLError as err:
        if err.errno == 1062: # Código para UNIQUE constraint violation
            print(f"Error: La entrada '{subcategoria}' ya existe en la base de datos (MySQL).")
            return False
        print(f"Error al insertar en la base de datos (MySQL): {err}")
        return False
    finally:
        if conn and conn.is_connected():
            conn.close()

def update_response(categoria, subcategoria, updates):
    """Actualiza una entrada existente en la base de datos (MySQL)."""
    conn = get_db_connection()
    if conn is None:
        return False
        
    set_clauses = []
    params = []

    for key, value in updates.items():
        if key in ['palabras_clave', 'nombre_video', 'embedding']:
            set_clauses.append(f"{key} = %s")
            params.append(value)
    
    if not set_clauses:
        print("No hay datos válidos para actualizar (MySQL).")
        if conn and conn.is_connected():
            conn.close()
        return False

    params.extend([categoria, subcategoria])
    query = f"UPDATE info_indio SET {', '.join(set_clauses)} WHERE categoria = %s AND subcategoria = %s"
    
    try:
        cursor = conn.cursor()
        cursor.execute(query, params)
        conn.commit()
        print(f"Entrada '{subcategoria}' actualizada en la base de datos (MySQL).")
        return True
    except MySQLError as err:
        print(f"Error al actualizar la base de datos (MySQL): {err}")
        return False
    finally:
        if conn and conn.is_connected():
            conn.close()


print(fetch_all_data())