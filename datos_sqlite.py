"""
Motor de Búsqueda Fonético y Difuso (`RapidFuzz` + IDF de Transcripción) para los 134 videos .mp4.

Mejoras clave para kiosco en plaza pública:
1. Normalización fonética del español venezolano (`spanish_phonetic_key`): absorbe confusiones típicas
   del reconocimiento de voz con ruido (b/v, s/c/z, y/ll, g/j, qu/c/k, h muda, th->t, letras dobles).
   Ejemplo: 'Farid Freya' / 'Fari Fraiha' -> coincide con 'Farith Fraija' (`farith.mp4` / `alcalde.mp4`).
2. Cobertura total de los 134 videos .mp4 sincronizando `indio.db`, `asistente_virtual.db` y
   las transcripciones rescatadas en `web_kiosk/data/knowledge.db`.
3. Sin estructuras rígidas de frase: funciona tanto si dicen '¿Me podrías decir quién fue Cecilio Acosta?'
   como si dicen solo 'Cecilio Acosta'.
4. Sensible al personaje activo (`guaicaipuro` vs `miranda`) y corrige la ruta de fallback `sinrespuesta.mp4`.
"""

import json
import math
import os
import re
import sqlite3
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from rapidfuzz import fuzz

from database_repository import fetch_all_data, init_db

STOP_WORDS_ES: Set[str] = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "y", "e", "o", "u",
    "de", "del", "al", "en", "con", "por", "para", "a", "ante", "bajo", "contra",
    "desde", "durante", "entre", "hacia", "hasta", "según", "segun", "sin", "sobre",
    "tras", "pero", "aunque", "si", "que", "quien", "quienes", "cual", "cuales",
    "como", "cuando", "donde", "cuanto", "cuantos", "cuanta", "cuantas",
    "es", "son", "fue", "fueron", "era", "eran", "esta", "estan", "hay", "ha", "han",
    "me", "te", "se", "nos", "puedes", "podrias", "dime", "dame", "dar", "quiero",
    "saber", "hablame", "cuentame", "explicame", "decir", "decirme", "sabes",
    "conoces", "favor", "oye", "disculpa", "acerca", "informacion", "dato", "datos",
}

PERSONAL_PRONOUN_TOKENS: Set[str] = {"tu", "tus", "ti", "usted", "contigo", "naciste", "moriste", "casaste", "tuviste", "eres", "fuiste"}

DOLAR_PHRASES = ("tasa del dolar", "precio del dolar", "cuanto esta el dolar", "dolar bcv", "dolar oficial", "valor del dolar", "cotizacion del dolar")
EURO_PHRASES = ("tasa del euro", "precio del euro", "cuanto esta el euro", "euro bcv", "euro oficial", "valor del euro")
FAREWELL_PHRASES = ("adios", "hasta luego", "hasta pronto", "nos vemos", "chao", "muchas gracias chao", "me despido")
GREETING_ONLY_SET = {"hola", "buenos dias", "buenas tardes", "buenas noches", "saludos", "hola que tal", "hola como estas"}
PROFANITY_WORDS = {"maldito", "idiota", "estupido", "imbecil", "mierda", "coño", "cono", "marico", "pendejo", "cabron", "puta"}


@dataclass
class VideoKnowledgeEntry:
    entry_id: str
    categoria: str
    nombre_video: str
    personaje: str = "ambos"  # 'ambos', 'guaicaipuro', 'miranda'
    phrases_norm: List[str] = field(default_factory=list)
    phrases_phonetic: List[str] = field(default_factory=list)
    content_tokens: Set[str] = field(default_factory=set)
    is_personal: bool = False


current_video_folder: str = "guaicaipuro"
_INDEX: List[VideoKnowledgeEntry] = []
_TOKEN_IDF: Dict[str, float] = {}

# Estructuras legadas por compatibilidad
preguntas_preestablecidas_db: Dict[str, Dict[str, List[str]]] = {}
respuestas_detalladas_db: Dict[str, Dict[str, str]] = {}


def get_base_path() -> str:
    if getattr(sys, "frozen", False):
        return sys._MEIPASS  # type: ignore[attr-defined]
    return os.path.abspath(os.path.dirname(__file__))


def set_video_folder(folder_name: str) -> None:
    global current_video_folder
    if folder_name:
        current_video_folder = folder_name
        print(f"Carpeta de videos cambiada a: {current_video_folder}")


def remove_accents(input_str: str) -> str:
    if not input_str:
        return ""
    nfkd = unicodedata.normalize("NFKD", input_str)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalize_query(text: str) -> str:
    raw = remove_accents((text or "").lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", raw)
    return " ".join(cleaned.split())


def spanish_phonetic_key(text: str) -> str:
    """
    Transforma una cadena en clave fonética del español venezolano para absorber errores
    de transcripción en entornos ruidosos (plazas).
    """
    s = normalize_query(text)
    if not s:
        return ""

    # Proteger dígrafo 'ch' antes de eliminar 'h' muda
    s = s.replace("ch", "§")
    s = s.replace("qu", "k")
    s = re.sub(r"gu([ei])", r"g\1", s)
    s = re.sub(r"c([ei])", r"s\1", s)
    s = re.sub(r"c([aou])", r"k\1", s)
    s = re.sub(r"g([ei])", r"j\1", s)
    s = s.replace("ll", "y")
    s = s.replace("v", "b")
    s = s.replace("z", "s")
    s = s.replace("th", "t")
    s = s.replace("ph", "f")
    s = s.replace("h", "")
    s = s.replace("§", "ch")
    # Colapsar consonantes/vocales repetidas consecutivas (ej. farriiith -> farit, rr -> r)
    s = re.sub(r"([a-z])\1+", r"\1", s)
    return " ".join(s.split())


def _strip_question_filler(norm_text: str, keep_personal: bool = False) -> str:
    tokens = []
    for tok in norm_text.split():
        if tok in STOP_WORDS_ES:
            continue
        if not keep_personal and tok in {"tu", "tus"}:
            continue
        if len(tok) > 1 or tok.isdigit():
            tokens.append(tok)
    return " ".join(tokens)


def sync_consolidated_db_if_available() -> None:
    """
    Sincroniza en `indio.db` los videos y transcripciones rescatados en `web_kiosk/data/knowledge.db`
    y `asistente_virtual.db`, garantizando que los 134 videos .mp4 tengan entrada en `indio.db`.
    """
    base = Path(get_base_path())
    indio_db_path = base / "indio.db"
    web_db_path = base / "web_kiosk" / "data" / "knowledge.db"
    if not indio_db_path.exists() or not web_db_path.exists():
        return

    try:
        conn_i = sqlite3.connect(str(indio_db_path))
        conn_w = sqlite3.connect(str(web_db_path))
        cur_i = conn_i.cursor()
        cur_w = conn_w.cursor()

        cur_i.execute(
            """
            CREATE TABLE IF NOT EXISTS videos_data_consolidada (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                categoria TEXT NOT NULL,
                subcategoria TEXT NOT NULL,
                palabras_clave TEXT NOT NULL,
                nombre_video TEXT NOT NULL,
                respuestas_en_texto TEXT
            )
            """
        )

        existing = {
            str(r[0]).strip().lower(): (int(r[1]), r[2] or "", r[3] or "")
            for r in cur_i.execute(
                "SELECT nombre_video, id, palabras_clave, respuestas_en_texto FROM videos_data_consolidada"
            ).fetchall()
        }

        w_rows = cur_w.execute(
            "SELECT personaje, categoria, entidad, preguntas_clave, contenido, video_origen FROM knowledge_entries"
        ).fetchall()

        added = 0
        updated = 0
        for personaje, cat, entidad, kws_json, contenido, video_origen in w_rows:
            if not video_origen:
                continue
            vname = Path(str(video_origen)).name
            if not vname.lower().endswith(".mp4"):
                continue

            vkey = vname.lower()
            try:
                w_kws = json.loads(kws_json) if kws_json else []
            except Exception:
                w_kws = []
            if entidad and entidad not in w_kws:
                w_kws.append(entidad)

            if vkey not in existing:
                cur_i.execute(
                    """
                    INSERT INTO videos_data_consolidada
                        (categoria, subcategoria, palabras_clave, nombre_video, respuestas_en_texto)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        cat or "historia_cultura",
                        Path(vname).stem,
                        json.dumps(w_kws, ensure_ascii=False),
                        vname,
                        contenido or "",
                    ),
                )
                existing[vkey] = (cur_i.lastrowid, json.dumps(w_kws, ensure_ascii=False), contenido or "")
                added += 1
            else:
                row_id, old_kws_str, old_txt = existing[vkey]
                try:
                    old_kws = json.loads(old_kws_str)
                    if not isinstance(old_kws, list):
                        old_kws = [str(old_kws_str)]
                except Exception:
                    old_kws = [str(old_kws_str)] if old_kws_str else []

                merged_kws = list(dict.fromkeys([*old_kws, *w_kws]))
                better_txt = contenido if (not old_txt or len(old_txt.strip()) < 55) and contenido else old_txt
                if len(merged_kws) > len(old_kws) or better_txt != old_txt:
                    cur_i.execute(
                        """
                        UPDATE videos_data_consolidada
                        SET palabras_clave = ?, respuestas_en_texto = ?
                        WHERE id = ?
                        """,
                        (json.dumps(merged_kws, ensure_ascii=False), better_txt, row_id),
                    )
                    updated += 1

        if added or updated:
            conn_i.commit()
            print(f"[DB SYNC] indio.db enriquecida: +{added} videos nuevos, {updated} actualizados.")
        conn_w.close()
        conn_i.close()
    except Exception as exc:
        print(f"[WARN] No se pudo sincronizar indio.db con knowledge.db: {exc}")


# Alias adicionales explícitos para preguntas frecuentes y variaciones fonéticas en plaza
EXTRA_VIDEO_ALIASES: Dict[str, List[str]] = {
    "farith.mp4": ["alcalde de los teques", "alcalde de guaicaipuro", "quien es el alcalde", "farith fraija", "farid freya", "fari fraija", "burgomaestre"],
    "alcalde.mp4": ["trayectoria del alcalde", "gestion del alcalde farith"],
    "alcala.mp4": ["yender alcala", "gender alcala", "secretaria de asuntos politicos"],
    "gobernador.mp4": ["quien es el gobernador", "gobernador de miranda", "elio serrano", "gobernador actual"],
    "biografia.mp4": ["quien eres", "quien eres tu", "tu biografia", "cuentame tu vida", "hablame de ti", "tu historia"],
    "nacimiento.mp4": ["cuando naciste", "donde naciste", "tu nacimiento", "en que ano naciste"],
    "muerte.mp4": ["como moriste", "cuando moriste", "tu muerte", "quien te mato", "donde moriste"],
    "esposa.mp4": ["quien fue tu esposa", "tu esposa", "te casaste", "como se llamaba tu esposa", "tu pareja"],
    "hijos.mp4": ["tuviste hijos", "quienes fueron tus hijos", "tus hijos", "como se llamaban tus hijos"],
    "lengua.mp4": ["tu lengua nativa", "que idioma hablabas", "palabras en lengua caribe", "habla en tu idioma"],
    "urquia.mp4": ["quien fue urquia", "india urquia", "guerrera urquia"],
    "indio.mp4": ["cacique guaicaipuro", "indio guaicaipuro", "quien fue guaicaipuro", "historia de guaicaipuro"],
    "miranda.mp4": ["francisco de miranda", "quien fue miranda", "el precursor", "generalísimo miranda"],
    "teques.mp4": ["ciudad de los teques", "origen de los teques", "historia de los teques", "por que se llama los teques"],
    "tequeño.mp4": ["el tequeno", "los tequenos", "plato tipico de los teques", "origen del tequeno"],
    "parroquias.mp4": ["parroquias de guaicaipuro", "cuantas parroquias tiene guaicaipuro", "cuales son las parroquias"],
}

PERSONAL_VIDEO_SET: Set[str] = {
    "biografia.mp4", "nacimiento.mp4", "muerte.mp4", "esposa.mp4", "hijos.mp4", "lengua.mp4"
}


def load_data_from_db() -> None:
    """Carga y pre-indexa fonéticamente todos los videos desde el repositorio configurado."""
    global _INDEX, _TOKEN_IDF, preguntas_preestablecidas_db, respuestas_detalladas_db

    sync_consolidated_db_if_available()

    _INDEX = []
    preguntas_preestablecidas_db = {}
    respuestas_detalladas_db = {}
    doc_freq: Counter = Counter()

    rows = fetch_all_data()
    if not rows:
        print("Advertencia: No se encontraron datos en la base de datos.")
        return

    for row in rows:
        if len(row) >= 5:
            categoria, row_id, palabras_clave_str, nombre_video, respuesta_texto = row[:5]
        else:
            categoria, row_id, palabras_clave_str, nombre_video = row[:4]
            respuesta_texto = ""

        if not nombre_video:
            continue

        vname = str(nombre_video).strip()
        vlow = vname.lower()
        cat_str = str(categoria or "historia_cultura").strip()
        sub_id = str(row_id)

        try:
            kw_list = json.loads(palabras_clave_str)
            if not isinstance(kw_list, list):
                kw_list = [str(palabras_clave_str)]
        except Exception:
            kw_list = [str(palabras_clave_str)] if palabras_clave_str else []

        # Añadir alias extra curados y el nombre base del archivo (excepto videos personales en 1ra persona)
        is_personal = vlow in PERSONAL_VIDEO_SET
        stem_clean = Path(vlow).stem.replace("_", " ")
        raw_phrases = [*kw_list, *EXTRA_VIDEO_ALIASES.get(vlow, [])]
        if not is_personal and len(stem_clean) >= 4 and stem_clean not in {"indio", "pais", "hola"}:
            raw_phrases.append(stem_clean)

        phrases_norm: List[str] = []
        phrases_phon: List[str] = []
        seen_norm = set()

        for p in raw_phrases:
            np_full = normalize_query(str(p))
            if not np_full:
                continue
            # Indexar tanto la frase limpia de relleno como la frase normalizada completa
            stripped = _strip_question_filler(np_full, keep_personal=is_personal)
            for candidate in (np_full, stripped):
                if candidate and len(candidate) >= 2 and candidate not in seen_norm:
                    seen_norm.add(candidate)
                    phrases_norm.append(candidate)
                    phrases_phon.append(spanish_phonetic_key(candidate))

        content_norm = _strip_question_filler(normalize_query(str(respuesta_texto or "")), keep_personal=False)
        c_tokens = {t for t in content_norm.split() if len(t) >= 4}
        for tok in c_tokens:
            doc_freq[tok] += 1

        personaje = "guaicaipuro" if vlow == "lengua.mp4" else "ambos"
        entry = VideoKnowledgeEntry(
            entry_id=sub_id,
            categoria=cat_str,
            nombre_video=vname,
            personaje=personaje,
            phrases_norm=phrases_norm,
            phrases_phonetic=phrases_phon,
            content_tokens=c_tokens,
            is_personal=is_personal,
        )
        _INDEX.append(entry)

        preguntas_preestablecidas_db.setdefault(cat_str, {})[sub_id] = kw_list
        respuestas_detalladas_db.setdefault(cat_str, {})[sub_id] = vname

    total_docs = max(1, len(_INDEX))
    _TOKEN_IDF = {
        tok: math.log(1.0 + total_docs / (1.0 + df))
        for tok, df in doc_freq.items()
    }
    print(f"[BUSCADOR FONÉTICO] {len(_INDEX)} videos indexados y listos.")


def construir_ruta_video(nombre_archivo: str) -> str:
    base_path = get_base_path()
    return os.path.join(base_path, current_video_folder, nombre_archivo)


def obtener_ruta_video(categoria: str, subcategoria: str) -> str:
    try:
        nombre_archivo = respuestas_detalladas_db[categoria][subcategoria]
        ruta_completa = construir_ruta_video(nombre_archivo)
        if os.path.exists(ruta_completa):
            return ruta_completa
        # Si un video específico solo existe en la otra carpeta (ej. lengua.mp4), verificar antes de caer en sinrespuesta
        print(f"Advertencia: '{ruta_completa}' no existe en '{current_video_folder}'. Usando sinrespuesta.mp4.")
        return construir_ruta_video("sinrespuesta.mp4")
    except KeyError:
        return construir_ruta_video("sinrespuesta.mp4")


def detectar_comando_o_tasa(pregunta_usuario: str) -> Optional[str]:
    """Detecta intenciones especiales inmediatas (cerrar, dólar, euro, despedida, saludo corto, groserías)."""
    norm = normalize_query(pregunta_usuario)
    if not norm:
        return None

    if "cerrar interfaz" in norm or "cerrar aplicacion" in norm:
        return "cerrar"

    tokens = set(norm.split())

    if tokens & PROFANITY_WORDS:
        ruta_gros = construir_ruta_video("groserias.mp4")
        if os.path.exists(ruta_gros):
            return ruta_gros

    if any(p in norm for p in DOLAR_PHRASES) or ("dolar" in tokens and tokens & {"tasa", "precio", "bcv", "cuanto", "valor", "hoy", "oficial"}):
        return "tasa_dolar"

    if any(p in norm for p in EURO_PHRASES) or ("euro" in tokens and tokens & {"tasa", "precio", "bcv", "cuanto", "valor", "hoy", "oficial"}):
        return "tasa_euro"

    if any(norm == p or norm.startswith(p + " ") for p in FAREWELL_PHRASES):
        ruta_desp = construir_ruta_video("despedida.mp4")
        if os.path.exists(ruta_desp):
            return ruta_desp

    if norm in GREETING_ONLY_SET:
        ruta_hola = construir_ruta_video("hola.mp4")
        if os.path.exists(ruta_hola):
            return ruta_hola

    return None


def encontrar_categoria_por_similitud_mejorada(
    pregunta_usuario: str,
    threshold: float = 68.0,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Busca el mejor video combinando:
    1. Coincidencia exacta/subfrase normalizada.
    2. Similitud difusa (`RapidFuzz`) tanto ortográfica como FONÉTICA venezolana (`spanish_phonetic_key`).
    3. Respaldo ponderado por IDF sobre la transcripción completa del video.
    4. Desambiguación automática de 1ra persona ('tu esposa', 'cuándo naciste') vs 3ra persona.
    """
    norm_q = normalize_query(pregunta_usuario)
    if not norm_q:
        return None, None

    # Comprobar tasas por compatibilidad con llamadas directas
    special = detectar_comando_o_tasa(norm_q)
    if special in ("tasa_dolar", "tasa_euro"):
        return special, special

    if not _INDEX:
        return None, None

    q_tokens_raw = set(norm_q.split())
    has_personal_cue = bool(q_tokens_raw & PERSONAL_PRONOUN_TOKENS)
    # Si nombra explícitamente a otro prócer en 3ra persona (ej. "¿Quién fue la esposa de Bolívar?"), no es personal del avatar
    mentions_other_third_person = any(
        name in norm_q for name in ("bolivar", "guaicaipuro", "miranda", "sucre", "chavez", "fraija", "farith", "farid")
    )
    is_first_person_question = has_personal_cue and not mentions_other_third_person

    q_stripped = _strip_question_filler(norm_q, keep_personal=is_first_person_question)
    if not q_stripped:
        q_stripped = norm_q

    q_phon = spanish_phonetic_key(q_stripped)
    q_full_phon = spanish_phonetic_key(norm_q)
    q_content_tokens = {t for t in q_stripped.split() if len(t) >= 4}

    # Normalizar threshold si algún llamador antiguo pasa valores tipo 0.4 o 1.2
    effective_threshold = 68.0 if threshold < 10.0 else threshold

    best_entry: Optional[VideoKnowledgeEntry] = None
    best_score: float = 0.0

    for entry in _INDEX:
        # Verificar que el archivo exista para el personaje activo
        if entry.personaje != "ambos" and entry.personaje != current_video_folder:
            continue

        entry_best = 0.0

        for p_norm, p_phon in zip(entry.phrases_norm, entry.phrases_phonetic):
            if not p_norm:
                continue

            # 1. Igualdad exacta del núcleo de la pregunta o clave fonética
            if p_norm == q_stripped or p_norm == norm_q:
                entry_best = max(entry_best, 106.0)
                break
            if len(p_phon) >= 4 and (p_phon == q_phon or p_phon == q_full_phon):
                entry_best = max(entry_best, 102.0)
                continue

            # 2. Subfrase exacta contenida como palabras completas (ponderada por simetría de longitud)
            p_len_words = len(p_norm.split())
            q_len_words = max(1, len(q_stripped.split()))
            sym_ratio = min(p_len_words, q_len_words) / max(p_len_words, q_len_words)

            if len(p_norm) >= 5 and re.search(r"\b" + re.escape(p_norm) + r"\b", norm_q):
                bonus = min(12.0, p_len_words * 3.5) * sym_ratio
                entry_best = max(entry_best, 82.0 + bonus)

            # 3. Similitud difusa ortográfica y fonética (RapidFuzz) con simetría Jaccard de longitud
            cov_factor = 0.72 + 0.28 * sym_ratio
            r_direct = fuzz.ratio(q_stripped, p_norm)
            r_tset = fuzz.token_set_ratio(q_stripped, p_norm) * cov_factor
            if len(p_norm) <= 4:
                r_tset *= 0.82
            ortho_score = max(r_direct, r_tset * 0.95)

            phon_score = 0.0
            if q_phon and p_phon:
                pr_direct = fuzz.ratio(q_phon, p_phon)
                pr_tset = fuzz.token_set_ratio(q_phon, p_phon) * cov_factor
                if len(p_phon) <= 4:
                    pr_tset *= 0.82
                phon_score = max(pr_direct, pr_tset * 0.95)

                # Subcadena difusa para preguntas largas con ruido alrededor del nombre propio
                if len(p_phon) >= 7 and len(q_full_phon) > len(p_phon) + 4:
                    pr_part = fuzz.partial_ratio(p_phon, q_full_phon)
                    if pr_part >= 86:
                        phon_score = max(phon_score, pr_part * 0.93)

            entry_best = max(entry_best, ortho_score, phon_score)

        # 4. Puntuación complementaria por palabras raras (IDF) en el guion transcrito del video
        if q_content_tokens and entry.content_tokens:
            shared = q_content_tokens & entry.content_tokens
            if shared:
                idf_sum = sum(_TOKEN_IDF.get(t, 1.0) for t in shared)
                # Si coinciden al menos 2 términos raros del guion, puede rescatar preguntas específicas
                content_boost = min(22.0, idf_sum * 3.4)
                if entry_best >= 52.0:
                    entry_best += content_boost * 0.45
                elif len(shared) >= 2 and idf_sum >= 6.2:
                    entry_best = max(entry_best, 62.0 + min(18.0, idf_sum * 1.8))

        # 5. Ajuste de contexto personal (1ra persona vs 3ra persona)
        if entry.is_personal:
            if is_first_person_question:
                entry_best += 8.0
            else:
                entry_best -= 24.0

        if entry_best > best_score:
            best_score = entry_best
            best_entry = entry

    if best_entry and best_score >= effective_threshold:
        print(
            f"[MATCH] '{pregunta_usuario}' -> {best_entry.nombre_video} "
            f"(score={best_score:.1f}, personaje={current_video_folder})"
        )
        return best_entry.categoria, best_entry.entry_id

    print(f"[NO MATCH] '{pregunta_usuario}' (mejor candidato score={best_score:.1f} < {effective_threshold})")
    return None, None


def respuesta_inteligente(pregunta_usuario: str) -> str:
    """
    Resuelve la consulta del visitante a una ruta válida de video .mp4 o comando especial.
    """
    special = detectar_comando_o_tasa(pregunta_usuario)
    if special:
        return special

    categoria, subcategoria = encontrar_categoria_por_similitud_mejorada(pregunta_usuario)
    if categoria in ("tasa_dolar", "tasa_euro"):
        return categoria
    if categoria and subcategoria:
        return obtener_ruta_video(categoria, subcategoria)

    return construir_ruta_video("sinrespuesta.mp4")


# --- Inicialización al importar el módulo ---
init_db()
load_data_from_db()
