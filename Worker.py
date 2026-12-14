import asyncio
import hashlib
import logging
import os
import queue
import tempfile
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from gemini_integration import get_gemini_response
from transcripcion_audio3 import capturar_y_transcribir

try:
    import edge_tts
except ImportError:
    edge_tts = None

TTS_TEMP_DIR = Path(tempfile.gettempdir()) / "indio_pyqt_tts_cache"
TTS_TEMP_DIR.mkdir(parents=True, exist_ok=True)


class TranscripcionWorker(QObject):
    """Worker en QThread que ejecuta la captura anti-ruido de plaza y emite el resultado a la GUI."""

    finished_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)
    error_signal = pyqtSignal(str)

    def __init__(self, video_queue, parent=None):
        super().__init__(parent)
        self.video_queue = video_queue

    def run_interaction_task(self):
        logging.info("Worker: Iniciando captura anti-ruido y transcripción en hilo secundario.")
        try:
            # Vaciar residuos previos de la cola si existieran
            while not self.video_queue.empty():
                try:
                    self.video_queue.get_nowait()
                except queue.Empty:
                    break

            capturar_y_transcribir(
                self.video_queue,
                status_callback=lambda st: self.status_signal.emit(st),
            )

            try:
                nueva_ruta = self.video_queue.get(timeout=1.5)
                self.finished_signal.emit(nueva_ruta)
            except queue.Empty:
                logging.warning("Worker: Cola vacía al finalizar captura.")
                self.finished_signal.emit("no_data")
        except Exception as exc:
            logging.error("Worker: Error crítico durante la interacción: %s", exc)
            self.error_signal.emit(f"Error: {exc}")
        finally:
            if self.thread() is not None:
                self.thread().quit()


class GeminiWorker(QObject):
    """Consulta Gemini y opcionalmente sintetiza el audio con Edge-TTS para que la respuesta no sea muda."""

    finished = pyqtSignal(str, str)  # (texto_respuesta, ruta_mp3_o_vacio)
    error = pyqtSignal(str)

    def __init__(self, pregunta: str, character: str = "guaicaipuro"):
        super().__init__()
        self.pregunta = pregunta
        self.character = character or "guaicaipuro"

    def run(self):
        try:
            respuesta = get_gemini_response(self.pregunta, character=self.character)
            audio_path = synthesize_tts_cached(respuesta, self.character)
            self.finished.emit(respuesta, audio_path)
        except Exception as exc:
            self.error.emit(str(exc))


class TTSOnlyWorker(QObject):
    """Sintetiza en voz alta textos cortos (como la tasa oficial BCV/Euro) en segundo plano."""

    finished = pyqtSignal(str, str)  # (texto, ruta_mp3_o_vacio)

    def __init__(self, texto: str, character: str = "guaicaipuro"):
        super().__init__()
        self.texto = texto
        self.character = character or "guaicaipuro"

    def run(self):
        audio_path = synthesize_tts_cached(self.texto, self.character)
        self.finished.emit(self.texto, audio_path)


def synthesize_tts_cached(texto: str, character: str = "guaicaipuro") -> str:
    """Genera audio MP3 neuronal gratuito con Edge-TTS (con caché en disco)."""
    if not edge_tts or not texto:
        return ""

    if character == "miranda":
        voice = os.environ.get("EDGE_VOICE_MIRANDA", "es-ES-AlvaroNeural")
        rate, pitch = "+0%", "-2Hz"
    else:
        voice = os.environ.get("EDGE_VOICE_GUAICAIPURO", "es-VE-SebastianNeural")
        rate, pitch = "-4%", "-6Hz"

    digest = hashlib.sha256(f"{voice}|{rate}|{pitch}|{texto.strip()}".encode("utf-8")).hexdigest()[:20]
    out_file = TTS_TEMP_DIR / f"{character}_{digest}.mp3"
    if out_file.exists() and out_file.stat().st_size > 256:
        return str(out_file)

    try:
        async def _run():
            comm = edge_tts.Communicate(text=texto, voice=voice, rate=rate, pitch=pitch)
            await comm.save(str(out_file))

        asyncio.run(_run())
        return str(out_file) if out_file.exists() else ""
    except Exception as exc:
        logging.warning("No se pudo generar voz Edge-TTS para el modal: %s", exc)
        return ""
