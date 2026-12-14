import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from rapidfuzz import fuzz

from backend.database import get_connection, normalize_text

STOP_WORDS = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "y", "e", "o", "u",
    "de", "del", "al", "en", "con", "por", "para", "a", "sobre", "acerca",
    "que", "quien", "quienes", "cual", "cuales", "como", "cuando", "donde",
    "es", "fue", "era", "son", "fueron", "hay", "tiene", "tienen",
    "me", "puedes", "podrias", "dime", "hablame", "cuentame", "explicame", "sabes",
    "por", "favor", "hola", "oye",
}

DOLAR_TRIGGERS = (
    "tasa del dolar",
    "precio del dolar",
    "cuanto esta el dolar",
    "dolar bcv",
    "tasa bcv",
    "dolar oficial",
    "valor del dolar",
)


@dataclass
class KnowledgeMatch:
    id: int
    personaje: str
    categoria: str
    entidad: str
    contenido: str
    score: float
    video_origen: str


def is_dolar_query(query: str) -> bool:
    norm = normalize_text(query)
    if any(t in norm for t in DOLAR_TRIGGERS):
        return True
    tokens = set(norm.split())
    return "dolar" in tokens and bool(tokens & {"tasa", "precio", "bcv", "cuanto", "valor", "hoy", "oficial"})


def search_knowledge(query: str, character: str = "guaicaipuro", top_k: int = 4) -> List[KnowledgeMatch]:
    """
    Búsqueda híbrida ultraligera (<3 ms en Raspberry Pi 4, 0 MB de PyTorch):
    Combina SQLite FTS5 (BM25 sin tildes) + coincidencia exacta/difusa (RapidFuzz) sobre entidad y alias.
    """
    norm_query = normalize_text(query)
    if not norm_query:
        return []

    query_tokens = [t for t in norm_query.split() if t not in STOP_WORDS and len(t) > 1]
    stripped_topic = " ".join(query_tokens) if query_tokens else norm_query

    conn = get_connection()
    try:
        cur = conn.cursor()
        candidate_scores: Dict[int, float] = {}
        rows_by_id: Dict[int, Any] = {}

        # 1. Recuperación rápida por FTS5 (OR entre tokens relevantes)
        fts_tokens = query_tokens if query_tokens else norm_query.split()
        if fts_tokens:
            fts_expr = " OR ".join(f'"{t}"*' for t in fts_tokens[:8] if t.isalnum())
            if fts_expr:
                fts_rows = cur.execute(
                    """
                    SELECT e.id, e.personaje, e.categoria, e.entidad, e.preguntas_clave,
                           e.contenido, e.video_origen, bm25(knowledge_fts, 3.0, 2.5, 1.0) AS rank
                    FROM knowledge_fts
                    JOIN knowledge_entries e ON e.id = knowledge_fts.rowid
                    WHERE knowledge_fts MATCH ?
                      AND (e.personaje = ? OR e.personaje = 'ambos')
                    ORDER BY rank
                    LIMIT 25
                    """,
                    (fts_expr, character),
                ).fetchall()
                for r in fts_rows:
                    rid = int(r["id"])
                    rows_by_id[rid] = r
                    # bm25 en SQLite es negativo (más negativo = mejor match)
                    bm25_pts = min(40.0, max(0.0, -float(r["rank"]) * 3.2))
                    candidate_scores[rid] = bm25_pts

        # 2. Barrido ligero sobre entidades/preguntas clave (son ~130 filas: toma <1.5 ms en Python)
        all_rows = cur.execute(
            """
            SELECT id, personaje, categoria, entidad, preguntas_clave, contenido, video_origen
            FROM knowledge_entries
            WHERE personaje = ? OR personaje = 'ambos'
            """,
            (character,),
        ).fetchall()

        for r in all_rows:
            rid = int(r["id"])
            rows_by_id[rid] = r
            score = candidate_scores.get(rid, 0.0)

            norm_ent = normalize_text(r["entidad"])
            try:
                kws = json.loads(r["preguntas_clave"])
            except Exception:
                kws = []

            best_kw_score = 0.0
            for kw in [r["entidad"], *kws]:
                nkw = normalize_text(str(kw))
                if not nkw:
                    continue
                if nkw == norm_query or nkw == stripped_topic:
                    best_kw_score = max(best_kw_score, 95.0)
                elif len(nkw) >= 4 and (nkw in norm_query):
                    # Frase clave contenida literalmente en la pregunta
                    word_bonus = min(30.0, len(nkw.split()) * 8.0)
                    best_kw_score = max(best_kw_score, 62.0 + word_bonus)
                else:
                    # Similitud difusa tolerante a pequeños errores de transcripción de voz
                    target_cmp = stripped_topic if len(stripped_topic) >= 3 else norm_query
                    ratio = fuzz.token_set_ratio(target_cmp, nkw)
                    if ratio >= 78:
                        best_kw_score = max(best_kw_score, (ratio - 50) * 1.4)

            # Evitar falsos positivos cuando solo coincide una palabra genérica muy corta
            if norm_ent and stripped_topic and fuzz.ratio(stripped_topic, norm_ent) >= 86:
                best_kw_score = max(best_kw_score, 88.0)

            total = score + best_kw_score
            # Ligera preferencia a entradas propias del personaje activo en preguntas personales ("tu vida", "tu muerte")
            if r["personaje"] == character:
                total += 6.0

            if total >= 32.0:
                candidate_scores[rid] = total

        ranked_ids = sorted(candidate_scores.keys(), key=lambda i: candidate_scores[i], reverse=True)[:top_k]
        matches: List[KnowledgeMatch] = []
        for rid in ranked_ids:
            r = rows_by_id[rid]
            matches.append(
                KnowledgeMatch(
                    id=rid,
                    personaje=r["personaje"],
                    categoria=r["categoria"],
                    entidad=r["entidad"],
                    contenido=r["contenido"],
                    score=round(candidate_scores[rid], 2),
                    video_origen=r["video_origen"] or "",
                )
            )
        return matches
    finally:
        conn.close()
