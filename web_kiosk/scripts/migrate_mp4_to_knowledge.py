"""
Script de rescate y migración de conocimiento desde las bases SQLite previas y los videos .mp4.

Funciones:
1. Consolida metadatos (entidades, alias, preguntas clave y textos previos) de `indio.db` y `asistente_virtual.db`.
2. Detecta videos sin texto, con texto truncado/inválido o específicos de cada personaje
   (ej. biografia, nacimiento, esposa, hijos, muerte, saludo) y extrae su audio directamente
   del .mp4 (usando PyAV, sin depender de ffmpeg externo) para transcribirlos a texto (es-VE).
3. Extrae fotogramas de referencia en PNG de Guaicaipuro y Miranda desde sus videos de reposo/escucha
   para usarlos en la interfaz web si se desea.
4. Guarda todo en `web_kiosk/data/knowledge.db` con índice FTS5 insensible a acentos.

Uso:
    python scripts/migrate_mp4_to_knowledge.py
    python scripts/migrate_mp4_to_knowledge.py --force-transcribe-all
"""

import argparse
import io
import json
import os
import sqlite3
import sys
import time
import wave
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import av
import speech_recognition as sr

# Permitir importar backend.database
WEB_KIOSK_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = WEB_KIOSK_DIR.parent
sys.path.insert(0, str(WEB_KIOSK_DIR))

from backend.database import init_db, normalize_text, upsert_entry  # noqa: E402

UI_SKIP_VIDEOS: Set[str] = {
    "inicio.mp4",
    "escucha.mp4",
    "escucha1.mp4",
    "escucha2.mp4",
    "escucha22.mp4",
    "analizando.mp4",
    "ia.mp4",
}

CHARACTER_SPECIFIC_VIDEOS: Dict[str, Tuple[str, List[str]]] = {
    "biografia.mp4": (
        "Biografía personal",
        ["tu biografía", "quién eres tú", "cuéntame tu historia", "háblame de tu vida", "resumen de tu historia"],
    ),
    "nacimiento.mp4": (
        "Nacimiento y origen",
        ["cuándo naciste", "dónde naciste", "tu nacimiento", "fecha de nacimiento"],
    ),
    "esposa.mp4": (
        "Esposa y pareja",
        ["quién fue tu esposa", "cómo se llamaba tu esposa", "te casaste", "tu pareja"],
    ),
    "hijos.mp4": (
        "Hijos y descendencia",
        ["quiénes fueron tus hijos", "tuviste hijos", "cómo se llamaban tus hijos"],
    ),
    "muerte.mp4": (
        "Muerte y legado final",
        ["cómo moriste", "cuándo moriste", "cómo fue tu muerte", "dónde moriste"],
    ),
    "lengua.mp4": (
        "Lengua nativa indígena",
        ["cuál era tu lengua nativa", "qué idioma hablabas", "lengua caribe", "hablas lengua indígena"],
    ),
    "saludo.mp4": (
        "Saludo de presentación",
        ["preséntate", "saludo inicial", "quién me atiende"],
    ),
    "hola.mp4": (
        "Saludo corto",
        ["hola", "buenos días", "buenas tardes", "qué tal"],
    ),
    "despedida.mp4": (
        "Despedida",
        ["adiós", "hasta luego", "gracias chao", "nos vemos"],
    ),
}

# Textos en indio.db que en realidad eran listas de preguntas pegadas por error o quedaron truncados
SUSPICIOUS_PREFIXES = (
    "quien eres tu",
    "quien fue tu esposa",
    "como se llamaban tus hijos",
    "como fue tu muerte",
    "donde naciste",
    "lengua nativa caribe",
)


def is_text_usable(text: Optional[str]) -> bool:
    if not text:
        return False
    clean = text.strip()
    if len(clean) < 55:
        return False
    norm = normalize_text(clean)
    for pref in SUSPICIOUS_PREFIXES:
        if norm.startswith(pref):
            return False
    # Detectar textos truncados a mitad de palabra (como "...destacado militar venezolano y h")
    last_char = clean[-1]
    if last_char.isalnum() and len(clean.split()[-1]) <= 2:
        return False
    return True


def extract_pcm_from_mp4(mp4_path: Path) -> Tuple[bytes, int]:
    """Extrae audio PCM 16-bit mono 16kHz desde un archivo .mp4 usando PyAV."""
    container = av.open(str(mp4_path))
    try:
        audio_stream = next((s for s in container.streams if s.type == "audio"), None)
        if audio_stream is None:
            return b"", 16000

        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        pcm_parts: List[bytes] = []

        for frame in container.decode(audio_stream):
            for rf in resampler.resample(frame):
                valid_bytes = rf.samples * 2
                pcm_parts.append(bytes(rf.planes[0])[:valid_bytes])

        for rf in resampler.resample(None):
            valid_bytes = rf.samples * 2
            pcm_parts.append(bytes(rf.planes[0])[:valid_bytes])

        return b"".join(pcm_parts), 16000
    finally:
        container.close()


def pcm_to_wav_bytes(pcm_data: bytes, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return buf.getvalue()


def transcribe_mp4(mp4_path: Path, recognizer: sr.Recognizer, language: str = "es-VE") -> str:
    """Transcribe la pista de voz de un .mp4 dividiendo en bloques de 40s si es largo."""
    if not mp4_path.exists():
        return ""

    pcm_data, rate = extract_pcm_from_mp4(mp4_path)
    if not pcm_data:
        return ""

    bytes_per_sec = rate * 2  # 16-bit mono
    chunk_bytes = 40 * bytes_per_sec
    texts: List[str] = []

    for offset in range(0, len(pcm_data), chunk_bytes):
        segment = pcm_data[offset : offset + chunk_bytes]
        if len(segment) < int(0.3 * bytes_per_sec):
            continue
        wav_bytes = pcm_to_wav_bytes(segment, rate)
        with sr.AudioFile(io.BytesIO(wav_bytes)) as source:
            audio_data = recognizer.record(source)

        for attempt in range(3):
            try:
                part = recognizer.recognize_google(audio_data, language=language)
                if part:
                    texts.append(part.strip())
                break
            except sr.UnknownValueError:
                break
            except sr.RequestError as err:
                print(f"    [WARN] Error de red STT en {mp4_path.name} (intento {attempt + 1}): {err}")
                time.sleep(1.5 * (attempt + 1))

    full_text = " ".join(texts).strip()
    if full_text and full_text[-1] not in ".!?":
        full_text += "."
    if full_text:
        full_text = full_text[0].upper() + full_text[1:]
    return full_text


def extract_character_portraits(project_root: Path, assets_dir: Path) -> None:
    """Extrae un fotograma nítido de Guaicaipuro y Miranda desde sus videos de escucha/reposo."""
    assets_dir.mkdir(parents=True, exist_ok=True)
    targets = {
        "guaicaipuro": ["escucha.mp4", "hola.mp4", "saludo.mp4"],
        "miranda": ["escucha.mp4", "hola.mp4", "saludo.mp4"],
    }
    for char_id, candidates in targets.items():
        out_file = assets_dir / f"{char_id}_reference.png"
        if out_file.exists():
            continue
        for fname in candidates:
            vpath = project_root / char_id / fname
            if not vpath.exists():
                continue
            try:
                container = av.open(str(vpath))
                vstream = next((s for s in container.streams if s.type == "video"), None)
                if vstream:
                    frame_img = None
                    for idx, frame in enumerate(container.decode(vstream)):
                        frame_img = frame.to_image()
                        if idx >= 10:  # Evitar primer frame negro de fade-in
                            break
                    if frame_img:
                        frame_img.save(str(out_file))
                        print(f"[ASSETS] Fotograma extraído para {char_id}: {out_file}")
                        container.close()
                        break
                container.close()
            except Exception as exc:
                print(f"[WARN] No se pudo extraer fotograma de {vpath}: {exc}")


def load_legacy_metadata(project_root: Path) -> Dict[str, Dict]:
    """
    Combina metadatos de `indio.db` y `asistente_virtual.db` indexados por nombre_video en minúsculas.
    """
    meta_by_video: Dict[str, Dict] = {}

    def ensure_slot(vname: str) -> Dict:
        key = vname.strip().lower()
        if key not in meta_by_video:
            stem = Path(key).stem.replace("_", " ").title()
            meta_by_video[key] = {
                "video": vname.strip(),
                "categoria": "historia_cultura",
                "entidad": stem,
                "keywords": set(),
                "texto": "",
            }
        return meta_by_video[key]

    # 1. Leer asistente_virtual.db (tiene nombres canónicos de entidades y categorías limpias)
    av_db = project_root / "asistente_virtual.db"
    if av_db.exists():
        conn = sqlite3.connect(str(av_db))
        cur = conn.cursor()
        try:
            for cat, entidad, alias_json, video_name in cur.execute(
                "SELECT categoria, entidad, alias, respuesta FROM conocimiento"
            ).fetchall():
                if not video_name or not str(video_name).lower().endswith(".mp4"):
                    continue
                slot = ensure_slot(video_name)
                if cat:
                    slot["categoria"] = str(cat).strip().lower()
                if entidad:
                    slot["entidad"] = str(entidad).strip().title()
                    slot["keywords"].add(str(entidad).strip())
                if alias_json:
                    try:
                        aliases = json.loads(alias_json)
                        if isinstance(aliases, list):
                            for a in aliases:
                                if str(a).strip():
                                    slot["keywords"].add(str(a).strip())
                    except Exception:
                        pass
        finally:
            conn.close()

    # 2. Leer indio.db (videos_data_consolidada + videos_data)
    indio_db = project_root / "indio.db"
    if indio_db.exists():
        conn = sqlite3.connect(str(indio_db))
        cur = conn.cursor()
        try:
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "videos_data_consolidada" in tables:
                for cat, kw_str, video_name, resp_txt in cur.execute(
                    "SELECT categoria, palabras_clave, nombre_video, respuestas_en_texto FROM videos_data_consolidada"
                ).fetchall():
                    if not video_name:
                        continue
                    slot = ensure_slot(video_name)
                    if kw_str:
                        try:
                            kws = json.loads(kw_str)
                            if isinstance(kws, list):
                                for k in kws:
                                    if str(k).strip():
                                        slot["keywords"].add(str(k).strip())
                            else:
                                slot["keywords"].add(str(kw_str).strip())
                        except Exception:
                            slot["keywords"].add(str(kw_str).strip())
                    if resp_txt and len(str(resp_txt).strip()) > len(slot["texto"]):
                        slot["texto"] = str(resp_txt).strip()

            if "videos_data" in tables:
                for cat, kw_str, video_name, resp_txt in cur.execute(
                    "SELECT categoria, palabras_clave, nombre_video, respuestas_en_texto FROM videos_data"
                ).fetchall():
                    if not video_name:
                        continue
                    slot = ensure_slot(video_name)
                    if kw_str and str(kw_str).strip():
                        slot["keywords"].add(str(kw_str).strip())
                    if resp_txt and len(str(resp_txt).strip()) > len(slot["texto"]):
                        slot["texto"] = str(resp_txt).strip()
        finally:
            conn.close()

    return meta_by_video


def run_migration(force_transcribe_all: bool = False) -> None:
    print(f"=== Iniciando migración de conocimiento hacia {WEB_KIOSK_DIR / 'data' / 'knowledge.db'} ===")
    init_db()

    assets_dir = WEB_KIOSK_DIR / "frontend" / "assets" / "characters"
    extract_character_portraits(PROJECT_ROOT, assets_dir)

    meta_by_video = load_legacy_metadata(PROJECT_ROOT)
    recognizer = sr.Recognizer()

    guaicaipuro_dir = PROJECT_ROOT / "guaicaipuro"
    miranda_dir = PROJECT_ROOT / "miranda"

    g_files = {f.name.lower(): f for f in guaicaipuro_dir.glob("*.mp4")} if guaicaipuro_dir.exists() else {}
    m_files = {f.name.lower(): f for f in miranda_dir.glob("*.mp4")} if miranda_dir.exists() else {}
    all_video_keys = sorted((set(g_files.keys()) | set(m_files.keys()) | set(meta_by_video.keys())) - UI_SKIP_VIDEOS)

    stats = {"reused_db": 0, "transcribed": 0, "skipped_empty": 0}

    for vkey in all_video_keys:
        if vkey in {"sinrespuesta.mp4", "groserias.mp4"}:
            continue

        meta = meta_by_video.get(
            vkey,
            {
                "video": vkey,
                "categoria": "historia_cultura",
                "entidad": Path(vkey).stem.replace("_", " ").title(),
                "keywords": {Path(vkey).stem.replace("_", " ")},
                "texto": "",
            },
        )

        # Caso 1: Video personal específico de cada personaje
        if vkey in CHARACTER_SPECIFIC_VIDEOS:
            entidad_titulo, extra_kws = CHARACTER_SPECIFIC_VIDEOS[vkey]
            combined_kws = sorted(set(meta["keywords"]) | set(extra_kws))

            for char_id, char_files in [("guaicaipuro", g_files), ("miranda", m_files)]:
                if vkey not in char_files:
                    continue
                mp4_file = char_files[vkey]
                print(f"[TRANSCRIBIENDO PERSONAL] {char_id}/{mp4_file.name} ...")
                transcript = transcribe_mp4(mp4_file, recognizer)
                if transcript:
                    upsert_entry(
                        entidad=f"{entidad_titulo} ({char_id.title()})",
                        contenido=transcript,
                        preguntas_clave=combined_kws,
                        personaje=char_id,
                        categoria="personal",
                        video_origen=f"{char_id}/{mp4_file.name}",
                        fuente="transcripcion_mp4",
                    )
                    stats["transcribed"] += 1
                    print(f"  -> OK ({len(transcript)} chars): {transcript[:95]}...")
                else:
                    stats["skipped_empty"] += 1
                    print(f"  -> [WARN] No se obtuvo transcripción para {char_id}/{mp4_file.name}")
            continue

        # Caso 2: Video de conocimiento general / local compartido por ambos personajes
        existing_text = meta.get("texto", "")
        keywords_list = sorted(meta["keywords"] | {meta["entidad"]})
        source_tag = "db_previa"

        if force_transcribe_all or not is_text_usable(existing_text):
            mp4_candidate = g_files.get(vkey) or m_files.get(vkey)
            if mp4_candidate:
                print(f"[TRANSCRIBIENDO MP4] {mp4_candidate.name} (texto previo ausente o incompleto)...")
                transcribed = transcribe_mp4(mp4_candidate, recognizer)
                if transcribed:
                    existing_text = transcribed
                    source_tag = "transcripcion_mp4"
                    stats["transcribed"] += 1
                    print(f"  -> OK ({len(existing_text)} chars): {existing_text[:95]}...")
                elif existing_text:
                    print(f"  -> [WARN] Usando texto parcial previo para {vkey}")
                    stats["reused_db"] += 1
                else:
                    stats["skipped_empty"] += 1
                    print(f"  -> [WARN] Sin audio reconocible en {mp4_candidate.name}")
                    continue
            elif not existing_text:
                stats["skipped_empty"] += 1
                continue
        else:
            stats["reused_db"] += 1

        # Elegir un título de entidad limpio si era un código corto
        entidad = meta["entidad"]
        if len(entidad) <= 4 and keywords_list:
            entidad = max(keywords_list, key=len).title()

        upsert_entry(
            entidad=entidad,
            contenido=existing_text,
            preguntas_clave=keywords_list,
            personaje="ambos",
            categoria=meta["categoria"],
            video_origen=meta["video"],
            fuente=source_tag,
        )

    print("\n=== Migración completada ===")
    print(f"  Textos verificados reutilizados de BD previa: {stats['reused_db']}")
    print(f"  Videos .mp4 transcritos desde pista de audio: {stats['transcribed']}")
    print(f"  Videos omitidos/vacíos: {stats['skipped_empty']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrar conocimiento de .mp4 y bases SQLite previas.")
    parser.add_argument(
        "--force-transcribe-all",
        action="store_true",
        help="Fuerza transcribir la pista de audio de TODOS los .mp4 aunque ya tengan texto en indio.db.",
    )
    args = parser.parse_args()
    run_migration(force_transcribe_all=args.force_transcribe_all)
