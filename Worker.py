from PyQt6.QtCore import QObject, pyqtSignal
import logging
import time
import queue
from gemini_integration import get_gemini_response
# Importaciones de la lógica de transcripción (se asume que existe)
from transcripcion_audio3 import capturar_y_transcribir

class TranscripcionWorker(QObject):
    """
    Clase Worker que contiene la lógica pesada (captura y transcripción)
    y se mueve a un QThread. Hereda de QObject para usar señales.
    """
    
    # Señales para comunicar resultados al hilo principal (GUI)
    finished_signal = pyqtSignal(str) # Emite la ruta del video o el texto de respuesta
    error_signal = pyqtSignal(str)    # Emite mensajes de error

    def __init__(self, video_queue, parent=None):
        super().__init__(parent)
        self.video_queue = video_queue # Cola de comunicación
        self._is_running = True

    def run_interaction_task(self):
        """
        Método que se ejecuta dentro del QThread.
        Contiene el bucle principal de la lógica de interacción/transcripción.
        """
        logging.info("Worker: Iniciando tarea de interacción/transcripción en hilo secundario.")
        
        try:
            # Llama a la función de transcripción que está bloqueando
            # capturar_y_transcribir llenará self.video_queue
            capturar_y_transcribir(self.video_queue)
            
            # Obtener el resultado de la cola (debe ser el último elemento)
            try:
                # Esperamos un tiempo corto por si la transcripción fue muy rápida
                # Si la cola está vacía después del retorno de capturar_y_transcribir, 
                # significa que la transcripción manejó el error internamente (ej. timeout)
                # O la cola se llenó justo antes de salir de capturar_y_transcribir
                nueva_ruta = self.video_queue.get(timeout=1) 
                
                # Emitir el resultado (ruta de video o texto) de vuelta al hilo principal
                self.finished_signal.emit(nueva_ruta)
                
            except queue.Empty:
                logging.warning("Worker: La cola de video estaba vacía al finalizar la transcripción. El worker terminará sin emitir resultado.")
                self.finished_signal.emit("no_data") # Señal para indicar que la transcripción terminó sin resultado claro

        except Exception as e:
            logging.error(f"Worker: Error crítico durante la interacción: {e}")
            self.error_signal.emit(f"Error: {e}")
        finally:
            # Esta línea es CLAVE: asegura que el hilo que aloja a este worker termine
            self.thread().quit() 
            logging.info("Worker: Tarea de interacción finalizada.")


class GeminiWorker(QObject):
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, pregunta):
        super().__init__()
        self.pregunta = pregunta

    def run(self):
        try:
            respuesta = get_gemini_response(self.pregunta)
            self.finished.emit(respuesta)
        except Exception as e:
            self.error.emit(str(e))