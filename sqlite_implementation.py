import sqlite3
import os
import json
import numpy as np

# Parámetros de conexión SQLite
# La ruta de la base de datos se basa en la ubicación de este archivo.
SQLITE_DB_PATH = os.path.join(os.path.dirname(__file__), "indio.db")

# NOTA: Los tipos de columna en MySQL y SQLite son diferentes (BLOB en ambos, pero 
# el tratamiento de INTEGER PRIMARY KEY AUTOINCREMENT es ligeramente distinto).
# Mantendremos la definición de la tabla con los tipos de SQLite aquí.

def get_db_connection():
    """Establece una conexión con la base de datos SQLite."""
    try:
        conn = sqlite3.connect(SQLITE_DB_PATH)
        # Permite acceder a columnas por nombre
        conn.row_factory = sqlite3.Row 
        return conn
    except sqlite3.Error as err:
        print(f"Error de conexión a SQLite: {err}")
        return None

def init_db():
    """Inicializa la base de datos y crea la tabla 'info_indio' si no existe."""
    conn = get_db_connection()
    if conn is None:
        print("No se pudo inicializar la base de datos por error de conexión.")
        return False
    try:
        cursor = conn.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS info_indio (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                categoria TEXT NOT NULL,
                subcategoria TEXT NOT NULL,
                palabras_clave TEXT NOT NULL, -- Cadena JSON de una lista de palabras/frases clave
                nombre_video TEXT NOT NULL,
                embedding BLOB,
                UNIQUE(categoria, subcategoria)
            );
        ''')
        conn.commit()
        print("Base de datos SQLite inicializada.")
        return True
    except sqlite3.Error as err:
        print(f"Error al crear la tabla: {err}")
        return False
    finally:
        conn.close()

def fetch_all_data():
    """
    Obtiene todos los datos necesarios (categoria, id, palabras_clave, nombre_video, embedding) 
    de la base de datos.
    Retorna una lista de tuplas.
    """
    conn = get_db_connection()
    if conn is None:
        return []
    try:
        cursor = conn.cursor()
        # Se usa id para consistencia aunque es el PRIMARY KEY
        cursor.execute('SELECT categoria, id, palabras_clave, nombre_video, respuestas_en_texto FROM videos_data_consolidada')
        rows = cursor.fetchall()
        return rows
    except sqlite3.Error as err:
        print(f"Error al consultar la base de datos: {err}")
        return []
    finally:
        conn.close()

def insert_response(categoria, subcategoria, palabras_clave_str, nombre_video, embedding_bytes):
    """
    Agrega una nueva entrada a la base de datos.
    palabras_clave_str debe ser una cadena JSON.
    """
    conn = get_db_connection()
    if conn is None:
        return False
    try:
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO info_indio (categoria, subcategoria, palabras_clave, nombre_video, embedding)
            VALUES (?, ?, ?, ?, ?)
        ''', (categoria, subcategoria, palabras_clave_str, nombre_video, embedding_bytes))
        conn.commit()
        print(f"Entrada '{subcategoria}' agregada a la base de datos con embedding (SQLite).")
        return True
    except sqlite3.IntegrityError:
        # Se utiliza IntegrityError para manejar el UNIQUE(categoria, subcategoria)
        print(f"Error: La entrada '{subcategoria}' ya existe en la base de datos (SQLite).")
        return False
    except sqlite3.Error as err:
        print(f"Error al insertar en la base de datos (SQLite): {err}")
        return False
    finally:
        conn.close()

def update_response(categoria, subcategoria, updates):
    """
    Actualiza una entrada existente en la base de datos.
    updates es un diccionario con los campos a actualizar: 
    {'palabras_clave': str_json, 'nombre_video': str, 'embedding': bytes}
    """
    conn = get_db_connection()
    if conn is None:
        return False
        
    set_clauses = []
    params = []

    for key, value in updates.items():
        if key in ['palabras_clave', 'nombre_video', 'embedding']:
            # SQLite usa '?' como placeholder
            set_clauses.append(f"{key} = ?")
            params.append(value)
    
    if not set_clauses:
        print("No hay datos válidos para actualizar (SQLite).")
        conn.close()
        return False

    params.extend([categoria, subcategoria])
    query = f"UPDATE videos_data SET {', '.join(set_clauses)} WHERE categoria = ? AND subcategoria = ?"
    
    try:
        cursor = conn.cursor()
        cursor.execute(query, params)
        conn.commit()
        print(f"Entrada '{subcategoria}' actualizada en la base de datos (SQLite).")
        return True
    except sqlite3.Error as err:
        print(f"Error al actualizar la base de datos (SQLite): {err}")
        return False
    finally:
        conn.close()
