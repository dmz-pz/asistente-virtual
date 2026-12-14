import json
import os
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.environ.get("KNOWLEDGE_DB_PATH", str(DATA_DIR / "knowledge.db")))


def normalize_text(text: str) -> str:
    """Convierte a minúsculas, quita tildes/diacríticos y limpia signos para búsqueda."""
    if not text:
        return ""
    nfd = unicodedata.normalize("NFD", text.lower())
    without_accents = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    cleaned = []
    for ch in without_accents:
        if ch.isalnum() or ch.isspace():
            cleaned.append(ch)
        else:
            cleaned.append(" ")
    return " ".join("".join(cleaned).split())


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db(db_path: Optional[Path] = None) -> None:
    """Crea la tabla principal y el índice FTS5 insensible a tildes con triggers automáticos."""
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS knowledge_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                personaje TEXT NOT NULL DEFAULT 'ambos',
                categoria TEXT NOT NULL DEFAULT 'historia_cultura',
                entidad TEXT NOT NULL,
                preguntas_clave TEXT NOT NULL DEFAULT '[]',
                contenido TEXT NOT NULL,
                video_origen TEXT DEFAULT '',
                fuente TEXT DEFAULT 'manual',
                actualizado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(personaje, video_origen, entidad)
            );

            CREATE INDEX IF NOT EXISTS idx_knowledge_personaje
                ON knowledge_entries(personaje);
            CREATE INDEX IF NOT EXISTS idx_knowledge_video
                ON knowledge_entries(video_origen);

            CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                entidad,
                preguntas_clave,
                contenido,
                content='knowledge_entries',
                content_rowid='id',
                tokenize='unicode61 remove_diacritics 2'
            );

            CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge_entries BEGIN
                INSERT INTO knowledge_fts(rowid, entidad, preguntas_clave, contenido)
                VALUES (new.id, new.entidad, new.preguntas_clave, new.contenido);
            END;

            CREATE TRIGGER IF NOT EXISTS knowledge_ad AFTER DELETE ON knowledge_entries BEGIN
                INSERT INTO knowledge_fts(knowledge_fts, rowid, entidad, preguntas_clave, contenido)
                VALUES ('delete', old.id, old.entidad, old.preguntas_clave, old.contenido);
            END;

            CREATE TRIGGER IF NOT EXISTS knowledge_au AFTER UPDATE ON knowledge_entries BEGIN
                INSERT INTO knowledge_fts(knowledge_fts, rowid, entidad, preguntas_clave, contenido)
                VALUES ('delete', old.id, old.entidad, old.preguntas_clave, old.contenido);
                INSERT INTO knowledge_fts(rowid, entidad, preguntas_clave, contenido)
                VALUES (new.id, new.entidad, new.preguntas_clave, new.contenido);
            END;
            """
        )
        conn.commit()
    finally:
        conn.close()


def upsert_entry(
    entidad: str,
    contenido: str,
    preguntas_clave: List[str],
    personaje: str = "ambos",
    categoria: str = "historia_cultura",
    video_origen: str = "",
    fuente: str = "manual",
    db_path: Optional[Path] = None,
) -> int:
    """Inserta o actualiza un registro de conocimiento manteniendo sincronizado FTS5."""
    clean_keywords = []
    seen = set()
    for kw in preguntas_clave or []:
        if not kw or not str(kw).strip():
            continue
        kw_str = str(kw).strip()
        key = normalize_text(kw_str)
        if key and key not in seen:
            seen.add(key)
            clean_keywords.append(kw_str)

    keywords_json = json.dumps(clean_keywords, ensure_ascii=False)
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        existing = cur.execute(
            """
            SELECT id FROM knowledge_entries
            WHERE personaje = ? AND video_origen = ? AND entidad = ?
            """,
            (personaje, video_origen, entidad),
        ).fetchone()

        if existing:
            entry_id = int(existing["id"])
            cur.execute(
                """
                UPDATE knowledge_entries
                SET categoria = ?,
                    preguntas_clave = ?,
                    contenido = ?,
                    fuente = ?,
                    actualizado_en = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (categoria, keywords_json, contenido.strip(), fuente, entry_id),
            )
        else:
            cur.execute(
                """
                INSERT INTO knowledge_entries
                    (personaje, categoria, entidad, preguntas_clave, contenido, video_origen, fuente)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    personaje,
                    categoria,
                    entidad.strip(),
                    keywords_json,
                    contenido.strip(),
                    video_origen.strip(),
                    fuente,
                ),
            )
            entry_id = int(cur.lastrowid)
        conn.commit()
        return entry_id
    finally:
        conn.close()


def list_entries(
    personaje: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 300,
    db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        clauses = []
        params: List[Any] = []
        if personaje and personaje != "todos":
            clauses.append("(personaje = ? OR personaje = 'ambos')")
            params.append(personaje)
        if search and search.strip():
            q = f"%{search.strip()}%"
            clauses.append("(entidad LIKE ? OR preguntas_clave LIKE ? OR contenido LIKE ? OR video_origen LIKE ?)")
            params.extend([q, q, q, q])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = cur.execute(
            f"""
            SELECT id, personaje, categoria, entidad, preguntas_clave, contenido, video_origen, fuente, actualizado_en
            FROM knowledge_entries
            {where_sql}
            ORDER BY entidad ASC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            try:
                d["preguntas_clave"] = json.loads(d["preguntas_clave"])
            except Exception:
                d["preguntas_clave"] = [d["preguntas_clave"]] if d["preguntas_clave"] else []
            result.append(d)
        return result
    finally:
        conn.close()


def update_entry_by_id(
    entry_id: int,
    entidad: str,
    contenido: str,
    preguntas_clave: List[str],
    personaje: str = "ambos",
    categoria: str = "historia_cultura",
    db_path: Optional[Path] = None,
) -> bool:
    keywords_json = json.dumps([k.strip() for k in preguntas_clave if str(k).strip()], ensure_ascii=False)
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE knowledge_entries
            SET personaje = ?,
                categoria = ?,
                entidad = ?,
                preguntas_clave = ?,
                contenido = ?,
                fuente = 'admin_editado',
                actualizado_en = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (personaje, categoria, entidad.strip(), keywords_json, contenido.strip(), entry_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def delete_entry_by_id(entry_id: int, db_path: Optional[Path] = None) -> bool:
    conn = get_connection(db_path)
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM knowledge_entries WHERE id = ?", (entry_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
