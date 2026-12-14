# Importaciones para PyQt6
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QGridLayout,
    QLabel,
    QLayout,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtMultimediaWidgets import QVideoWidget
from PyQt6.QtCore import (
    QEasingCurve,
    QFile,
    QPropertyAnimation,
    QTextStream,
    QThread,
    QTimer,
    QUrl,
    Qt,
    pyqtSignal,
)

import logging
import os
import queue
import sys

# --- Configuración de backend multimedia por plataforma ---
if sys.platform.startswith("win"):
    os.environ["QT_MULTIMEDIA_PREFERRED_PLUGINS"] = "windowsmediafoundation"
elif sys.platform.startswith("linux"):
    os.environ["QT_QPA_PLATFORM"] = "xcb"
    os.environ["QT_MULTIMEDIA_PREFERRED_PLUGINS"] = "gstreamer"

from datos_sqlite import set_video_folder
from rutas import get_video_path, set_carpeta
from Worker import GeminiWorker, TTSOnlyWorker, TranscripcionWorker

logging.basicConfig(
    filename="app.log",
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)


class CharacterSelectionWidget(QWidget):
    """
    Superpone dos áreas táctiles invisibles (Miranda a la izquierda, Guaicaipuro a la derecha)
    sobre el video inicial ('inicio.mp4'), adaptándose a cualquier resolución de pantalla.
    """

    def __init__(self, parent=None, callback_a=None, callback_b=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.layout = QGridLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        # Lado izquierdo -> Miranda (según disposición visual de inicio.mp4)
        self.btn_left = QPushButton("")
        self.btn_left.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.btn_left.setStyleSheet("background-color: transparent; border: none;")
        self.btn_left.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_left.setFlat(True)
        self.btn_left.clicked.connect(lambda: callback_a("miranda") if callback_a else None)

        # Lado derecho -> Guaicaipuro
        self.btn_right = QPushButton("")
        self.btn_right.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.btn_right.setStyleSheet("background-color: transparent; border: none;")
        self.btn_right.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_right.setFlat(True)
        self.btn_right.clicked.connect(lambda: callback_b("guaicaipuro") if callback_b else None)

        self.layout.setRowStretch(0, 1)
        self.layout.setColumnStretch(0, 1)
        self.layout.setColumnStretch(1, 1)

        self.layout.addWidget(self.btn_left, 0, 0)
        self.layout.addWidget(self.btn_right, 0, 1)


class MainWindow(QMainWindow):
    mostrar_texto_signal = pyqtSignal(str, str)  # (texto, ruta_audio_mp3)

    def __init__(self):
        super().__init__()
        self.mostrar_texto_signal.connect(self.mostrar_texto_modal)

        self.name_folder = None
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        self.main_view = self.create_main_view()
        self.stack.addWidget(self.main_view)
        self.stack.setCurrentWidget(self.main_view)

        # Variables de control de flujo
        self.reproducir_saludo = True
        self.loop_escucha = False
        self.video_queue = queue.Queue()
        self.interactuar_activo = False

        # Hilos secundarios
        self.worker: TranscripcionWorker | None = None
        self.thread: QThread | None = None
        self.aux_thread: QThread | None = None
        self.aux_worker: QObject | None = None

        # Reproductor secundario exclusivo para voz TTS en respuestas de Gemini / Tasa BCV
        self.tts_player = QMediaPlayer()
        self.tts_audio_output = QAudioOutput()
        self.tts_player.setAudioOutput(self.tts_audio_output)
        self.tts_audio_output.setVolume(1.0)

        self.BASE_DIR = os.path.dirname(os.path.abspath(__file__))
        self.INITIAL_VIDEO = os.path.join(self.BASE_DIR, "miranda", "inicio.mp4")
        if not os.path.exists(self.INITIAL_VIDEO):
            self.INITIAL_VIDEO = os.path.join(self.BASE_DIR, "guaicaipuro", "inicio.mp4")
        self.play_video(self.INITIAL_VIDEO, loop=True)

    def enable_kiosk_mode(self, hide_cursor: bool = False):
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setWindowFlags(self.windowFlags())
        self.showFullScreen()
        if hide_cursor:
            from PyQt6.QtGui import QCursor
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.BlankCursor))

    def on_character_selected(self, folder_name: str):
        is_initial_selection = self.name_folder is None
        print(f"Personaje seleccionado: {folder_name}")

        self.name_folder = folder_name
        set_carpeta(folder_name)
        set_video_folder(folder_name)
        self.update_video_paths()

        logging.info("Personaje seleccionado: %s", folder_name)

        if is_initial_selection or self.isVisible():
            self.selection_overlay.btn_left.setEnabled(False)
            self.selection_overlay.btn_right.setEnabled(False)
            self.selection_overlay.hide()
            self.start_interaction()

    def create_main_view(self):
        main_widget = QWidget()
        main_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.setWindowTitle("Asistente Histórico y Cultural - Kiosco")
        self.setGeometry(0, 0, 1280, 720)

        self.media_player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.media_player.setAudioOutput(self.audio_output)
        self.audio_output.setVolume(1.0)

        # QVideoWidget estándar (sin omitir saludo al tocar la pantalla)
        self.video_widget = QVideoWidget()
        self.media_player.setVideoOutput(self.video_widget)
        self.media_player.mediaStatusChanged.connect(self.handle_media_status)

        video_container = QWidget()
        video_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        video_overlay_layout = QGridLayout(video_container)
        video_overlay_layout.setContentsMargins(0, 0, 0, 0)
        video_overlay_layout.setSpacing(0)

        video_overlay_layout.addWidget(self.video_widget, 0, 0)

        self.selection_overlay = CharacterSelectionWidget(
            callback_a=self.on_character_selected,
            callback_b=self.on_character_selected,
        )
        self.selection_overlay.setStyleSheet("background-color: transparent;")
        video_overlay_layout.addWidget(self.selection_overlay, 0, 0)
        self.selection_overlay.show()

        # Indicador discreto de estado del micrófono en la esquina superior
        self.mic_status_badge = QLabel("", video_container)
        self.mic_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mic_status_badge.setStyleSheet(
            """
            QLabel {
                background-color: rgba(15, 23, 42, 0.82);
                color: #F8FAFC;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 18px;
                font-weight: bold;
                padding: 8px 18px;
                border-radius: 16px;
                border: 1px solid rgba(255, 255, 255, 0.2);
            }
            """
        )
        self.mic_status_badge.hide()
        video_overlay_layout.addWidget(
            self.mic_status_badge,
            0,
            0,
            alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter,
        )

        self.field_text = QTextEdit(main_widget)
        self.field_text.setVisible(False)

        main_layout.addWidget(video_container, stretch=1)
        main_layout.addWidget(self.field_text)
        main_widget.setLayout(main_layout)
        return main_widget

    def update_mic_badge(self, status_code: str):
        labels = {
            "calibrating": "🎙️ Filtrando ruido ambiente...",
            "listening": "🎙️ Escuchando tu pregunta...",
            "speaking_detected": "🟢 Voz detectada, te escucho...",
            "cleaning_audio": "✨ Limpiando ruido externo...",
            "transcribing": "🧠 Interpretando pregunta...",
        }
        txt = labels.get(status_code, "")
        if txt:
            self.mic_status_badge.setText(txt)
            self.mic_status_badge.adjustSize()
            self.mic_status_badge.show()
        else:
            self.mic_status_badge.hide()

    def get_video_path(self, filename: str) -> str:
        return get_video_path(filename)

    def start_interaction(self):
        if self.name_folder is None:
            return

        if not self.interactuar_activo:
            self.interactuar_activo = True
            if self.reproducir_saludo:
                logging.info("Reproduciendo el video completo de saludo.")
                self.reproducir_saludo = False
                self.play_video(self.SALUDO_VIDEO)
            else:
                self.run_interaction_start_worker()

    def run_interaction_start_worker(self):
        if self.thread is not None and self.thread.isRunning():
            logging.warning("El worker de transcripción ya está activo.")
            return

        logging.info("Iniciando TranscripcionWorker con filtro de plaza...")
        self.loop_escucha = True
        self.play_video(self.ESCUCHA_VIDEO, loop=True)

        self.thread = QThread()
        self.worker = TranscripcionWorker(video_queue=self.video_queue)
        self.worker.moveToThread(self.thread)

        self.thread.started.connect(self.worker.run_interaction_task)
        self.worker.status_signal.connect(self.update_mic_badge)
        self.worker.finished_signal.connect(self.handle_worker_result)
        self.worker.error_signal.connect(self.handle_worker_error)

        self.worker.finished_signal.connect(self.thread.quit)
        self.worker.finished_signal.connect(self.worker.deleteLater)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.finished.connect(self.reset_thread_references)

        self.thread.start()

    def reset_thread_references(self):
        self.thread = None
        self.worker = None

    def handle_worker_error(self, message: str):
        logging.error("Error del Worker: %s", message)
        self.mic_status_badge.hide()
        self.reset_to_initial_state()

    def handle_worker_result(self, nueva_ruta: str):
        logging.info("Resultado recibido en GUI: %s", nueva_ruta)
        self.mic_status_badge.hide()
        self.loop_escucha = False
        self.media_player.stop()

        if nueva_ruta == "cerrar":
            self.close()
            return

        if isinstance(nueva_ruta, str) and nueva_ruta.startswith("DOLAR::"):
            self.play_video(self.IA)
            valor = nueva_ruta.split("::", 1)[1]
            self._launch_tts_modal(valor)
            return

        if isinstance(nueva_ruta, str) and not nueva_ruta.lower().endswith((".mp4", ".avi", ".mov", "no_data")):
            self.play_video(self.IA)
            self._launch_gemini_modal(nueva_ruta)
            return

        if nueva_ruta == "no_data" or nueva_ruta is None:
            self.update_video(self.SIN_RESPUESTA_VIDEO)
            return

        self.update_video(nueva_ruta)

    def _launch_tts_modal(self, texto: str):
        self.aux_thread = QThread()
        self.aux_worker = TTSOnlyWorker(texto, character=self.name_folder or "guaicaipuro")
        self.aux_worker.moveToThread(self.aux_thread)
        self.aux_thread.started.connect(self.aux_worker.run)
        self.aux_worker.finished.connect(self.mostrar_texto_signal.emit)
        self.aux_worker.finished.connect(self.aux_thread.quit)
        self.aux_worker.finished.connect(self.aux_worker.deleteLater)
        self.aux_thread.finished.connect(self.aux_thread.deleteLater)
        self.aux_thread.start()

    def _launch_gemini_modal(self, pregunta: str):
        self.aux_thread = QThread()
        self.aux_worker = GeminiWorker(pregunta, character=self.name_folder or "guaicaipuro")
        self.aux_worker.moveToThread(self.aux_thread)
        self.aux_thread.started.connect(self.aux_worker.run)
        self.aux_worker.finished.connect(self.mostrar_texto_signal.emit)
        self.aux_worker.finished.connect(self.aux_thread.quit)
        self.aux_worker.finished.connect(self.aux_worker.deleteLater)
        self.aux_thread.finished.connect(self.aux_thread.deleteLater)
        self.aux_worker.error.connect(self.handle_worker_error)
        self.aux_thread.start()

    def mostrar_texto_modal(self, texto: str, audio_path: str = "", segundos: int = 15):
        def show_dialog():
            dialog = QDialog(self)
            dialog.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            dialog.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

            main_rect = self.geometry()
            horizontal_margin = 45
            target_width = max(320, main_rect.width() - horizontal_margin)

            html_text = f"<p style='line-height: 1.45em; text-align: center;'>{texto}</p>"
            layout = QVBoxLayout(dialog)

            label = QLabel(html_text)
            label.setWordWrap(True)
            label.setFixedWidth(target_width)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

            label.setStyleSheet(
                """
                QLabel {
                    background-color: rgba(20, 24, 34, 0.95);
                    color: #FFFFFF;
                    font-family: 'Segoe UI', 'Helvetica', 'Arial', sans-serif;
                    font-size: 28px;
                    font-weight: bold;
                    border-radius: 18px;
                    padding: 28px 36px;
                    border: 1px solid rgba(255, 255, 255, 0.18);
                }
                """
            )
            dialog.setStyleSheet("QDialog { background-color: transparent; padding: 10px; }")

            layout.addWidget(label)
            dialog.setLayout(layout)
            dialog.setModal(True)
            dialog.adjustSize()

            new_x = main_rect.x() + (horizontal_margin // 2)
            new_y = main_rect.y() + main_rect.height() - dialog.height() - 24
            dialog.move(int(new_x), int(new_y))

            dialog.closing_started = False

            def start_fade_out():
                if dialog.closing_started:
                    return
                dialog.closing_started = True
                self.tts_player.stop()
                dialog.fade_out_animation = QPropertyAnimation(dialog, b"windowOpacity")
                dialog.fade_out_animation.setDuration(500)
                dialog.fade_out_animation.setStartValue(1.0)
                dialog.fade_out_animation.setEndValue(0.0)
                dialog.fade_out_animation.setEasingCurve(QEasingCurve.Type.InQuad)
                dialog.fade_out_animation.finished.connect(dialog.accept)
                dialog.fade_out_animation.start()

            def reiniciar_interaccion():
                try:
                    self.tts_player.mediaStatusChanged.disconnect(on_tts_status)
                except Exception:
                    pass
                self.interactuar_activo = False
                self.reproducir_saludo = False
                self.start_interaction()

            def on_tts_status(st):
                if st == QMediaPlayer.MediaStatus.EndOfMedia:
                    QTimer.singleShot(600, start_fade_out)

            dialog.fade_in_animation = QPropertyAnimation(dialog, b"windowOpacity")
            dialog.fade_in_animation.setDuration(500)
            dialog.fade_in_animation.setStartValue(0.0)
            dialog.fade_in_animation.setEndValue(1.0)
            dialog.fade_in_animation.setEasingCurve(QEasingCurve.Type.OutQuad)
            dialog.fade_in_animation.start()

            dialog.finished.connect(reiniciar_interaccion)
            dialog.show()

            # Reproducir voz neuronal si está disponible; si no, cerrar tras el temporizador
            if audio_path and os.path.exists(audio_path):
                self.tts_player.mediaStatusChanged.connect(on_tts_status)
                self.tts_player.setSource(QUrl.fromLocalFile(audio_path))
                self.tts_player.play()
                # Respaldo máximo de seguridad (45s) por si el evento de audio fallara
                dialog.exit_timer = QTimer(dialog)
                dialog.exit_timer.setSingleShot(True)
                dialog.exit_timer.timeout.connect(start_fade_out)
                dialog.exit_timer.start(45000)
            else:
                dialog.exit_timer = QTimer(dialog)
                dialog.exit_timer.setSingleShot(True)
                dialog.exit_timer.timeout.connect(start_fade_out)
                dialog.exit_timer.start(segundos * 1000)

        QTimer.singleShot(1200, show_dialog)

    def update_video(self, nueva_ruta: str):
        try:
            if not os.path.exists(nueva_ruta):
                raise FileNotFoundError(f"El archivo de video no existe: {nueva_ruta}")
            self.media_player.setSource(QUrl.fromLocalFile(nueva_ruta))
            self.media_player.play()
        except Exception as exc:
            logging.error("Error al actualizar el video: %s", exc)
            self.reset_to_initial_state()

    def play_video(self, video_path: str, loop: bool = False):
        try:
            if not os.path.exists(video_path):
                raise FileNotFoundError(f"El archivo de video no existe: {video_path}")
            logging.info("Reproduciendo video: %s", video_path)
            self.media_player.setSource(QUrl.fromLocalFile(video_path))
            self.media_player.play()
        except Exception as exc:
            logging.error("Error al reproducir el video: %s", exc)

    def handle_media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            current_video = self.media_player.source().toString()

            if self.loop_escucha and current_video == QUrl.fromLocalFile(self.ESCUCHA_VIDEO).toString():
                self.media_player.play()
                return
            if current_video == QUrl.fromLocalFile(self.INITIAL_VIDEO).toString():
                self.media_player.play()
                return
            if hasattr(self, "ANALIZANDO") and current_video == QUrl.fromLocalFile(self.ANALIZANDO).toString():
                self.media_player.play()
                return
            if hasattr(self, "CONOCIMIENTO") and current_video == QUrl.fromLocalFile(self.CONOCIMIENTO).toString():
                self.reproducir_saludo = False
                self.interactuar_activo = False
                self.start_interaction()
                return

            self.on_video_end()

    def on_video_end(self):
        current_video = self.media_player.source().toString()
        self.loop_escucha = False

        if (
            current_video == QUrl.fromLocalFile(self.SIN_RESPUESTA_VIDEO).toString()
            or current_video == QUrl.fromLocalFile(self.DESPEDIDA).toString()
        ):
            self.reset_to_initial_state()
            return

        if current_video == QUrl.fromLocalFile(self.IA).toString():
            self.play_video(self.ANALIZANDO, loop=True)
            return

        if current_video != QUrl.fromLocalFile(self.INITIAL_VIDEO).toString():
            logging.info("Video finalizado (saludo o respuesta). Pasando a escucha.")
            self.interactuar_activo = False
            self.reproducir_saludo = False
            self.start_interaction()

    def reset_to_initial_state(self):
        logging.info("Restaurando pantalla inicial de selección de personaje.")
        self.mic_status_badge.hide()
        self.tts_player.stop()
        self.name_folder = None
        self.play_video(self.INITIAL_VIDEO, loop=True)
        self.selection_overlay.btn_left.setEnabled(True)
        self.selection_overlay.btn_right.setEnabled(True)
        self.selection_overlay.show()
        self.interactuar_activo = False
        self.reproducir_saludo = True

    def update_video_paths(self):
        self.ESCUCHA_VIDEO = self.get_video_path("escucha.mp4")
        self.SALUDO_VIDEO = self.get_video_path("saludo.mp4")
        self.SIN_RESPUESTA_VIDEO = self.get_video_path("sinrespuesta.mp4")
        self.DESPEDIDA = self.get_video_path("despedida.mp4")
        self.IA = self.get_video_path("IA.mp4")
        self.CONOCIMIENTO = self.get_video_path("conocimientos.mp4")
        self.ANALIZANDO = self.get_video_path("analizando.mp4")


if __name__ == "__main__":
    app = QApplication(sys.argv)

    try:
        style_file = QFile("styles.qss")
        if style_file.open(QFile.OpenModeFlag.ReadOnly | QFile.OpenModeFlag.Text):
            stream = QTextStream(style_file)
            app.setStyleSheet(stream.readAll())
            style_file.close()
    except Exception as exc:
        print(f"Advertencia: No se pudo cargar styles.qss: {exc}")

    window = MainWindow()
    window.enable_kiosk_mode(hide_cursor=False)
    sys.exit(app.exec())
