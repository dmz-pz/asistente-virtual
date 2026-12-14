# Importaciones para PyQt6
from PyQt6.QtWidgets import (QApplication, QMainWindow, QVBoxLayout, QPushButton,
                             QWidget, QHBoxLayout, QLabel, QStackedWidget,
                            QTextEdit, QDialog, QGridLayout, QSizePolicy, QLayout) 
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput 
from PyQt6.QtMultimediaWidgets import QVideoWidget
# Importamos QThread y otros objetos de QtCore
from PyQt6.QtCore import QUrl, QTimer, Qt, QFile, QTextStream, pyqtSignal, QThread, QPropertyAnimation, QEasingCurve, QRect 
from PyQt6.QtGui import QPixmap

import os
import sys
import logging
import queue
import time

# --- FIX CLAVE PARA AUDIO (SOLUCIÓN) ---
if sys.platform.startswith('win'):
    os.environ['QT_MULTIMEDIA_PREFERRED_PLUGINS'] = 'windowsmediafoundation'
# ----------------------------------------

# ----------------------------------------------------------------------
# --- FIX CLAVE PARA REPRODUCCIÓN EN WINDOWS Y LINUX/UNIX (SOLUCIÓN) ---
# En Windows: Forzamos el uso de Windows Media Foundation
if sys.platform.startswith('win'):
    os.environ['QT_MULTIMEDIA_PREFERRED_PLUGINS'] = 'windowsmediafoundation' 
    
# En Linux (incluyendo Raspberry Pi OS): Forzamos el uso de GStreamer
# Esto es CRUCIAL si el backend por defecto no funciona correctamente.
elif sys.platform.startswith('linux') or sys.platform.startswith('raspbian'):
    # Nota: 'raspbian' no es un valor de sys.platform, pero si se usa
    # un entorno virtual o compilación específica, es bueno estar seguro.
    # El valor más común en Raspbian/Debian es 'linux'.
    os.environ['QT_QPA_PLATFORM'] = 'xcb' # A veces ayuda con la integración gráfica
    # Forzamos GStreamer, que es el backend de video en Linux
    os.environ['QT_MULTIMEDIA_PREFERRED_PLUGINS'] = 'gstreamer'
# ----------------------------------------------------------------------

# Importaciones de módulos locales (Asegúrate de que 'Worker', 'datos_sqlite' y 'rutas' existan)
#from datos_sqlite import set_video_folder 
from datos_sqlite import set_video_folder
from rutas import set_carpeta, get_video_path
from Worker import TranscripcionWorker, GeminiWorker
from gemini_integration import get_gemini_response


# Configurar el registro
logging.basicConfig(
    filename="app.log",
    level=logging.DEBUG,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

# -------------------------------------------------------------
# 1. WIDGET DE SELECCIÓN INVISIBLE (maneja la división Izq/Der)
# -------------------------------------------------------------
class CharacterSelectionWidget(QWidget):
    """
    Widget contenedor que superpone dos botones transparentes (guaicaipuro y miranda)
    sobre el área del video. Cada botón cubre exactamente la mitad del widget.
    """
    def __init__(self, parent=None, callback_a=None, callback_b=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding) 

        # Layout de rejilla para dividir el espacio en 1x2 (izquierda/derecha)
        self.layout = QGridLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        # Botón Izquierdo (Guaicaipuro) - Lado 0
        self.btn_left = QPushButton("")
        self.btn_left.setFixedHeight(1000) 
        self.btn_left.setStyleSheet("background-color: red;")
        self.btn_left.setCursor(Qt.CursorShape.PointingHandCursor)

        # Llama a on_character_selected('guaicaipuro')
        self.btn_left.clicked.connect(lambda: callback_a('miranda') if callback_a else None)
        self.btn_left.setFlat(True)
        
        # Botón Derecho (Miranda) - Lado 1
        self.btn_right = QPushButton("") 
        self.btn_right.setFixedHeight(1000)
        self.btn_right.setStyleSheet("background-color: transparent;")
        self.btn_right.setCursor(Qt.CursorShape.PointingHandCursor) 

        # Llama a on_character_selected('miranda')
        self.btn_right.clicked.connect(lambda: callback_b('guaicaipuro') if callback_b else None)
        self.btn_right.setFlat(True)

        # 1. Hacer que la FILA 0 se estire para ocupar todo el alto disponible
        # setRowStretch(índice de fila, factor de estiramiento)
        self.layout.setRowStretch(0, 1)

        # 2. Hacer que la COLUMNA 0 se estire para ocupar el 50% del ancho
        # setColumnStretch(índice de columna, factor de estiramiento)
        self.layout.setColumnStretch(0, 1) 

        # 3. Hacer que la COLUMNA 1 se estire para ocupar el 50% del ancho restante
        self.layout.setColumnStretch(1, 1)  

        # Añadir botones a la rejilla: ocupa toda la fila, dividida en 2 columnas
        self.layout.addWidget(self.btn_left, 0, 0) 
        self.layout.addWidget(self.btn_right, 0, 1)   
        
# -------------------------------------------------------------
# 2. WIDGET DE VIDEO (maneja solo la omisión del saludo)
# -------------------------------------------------------------
class ClickableVideoWidget(QVideoWidget):
    """
    Subclase de QVideoWidget que detecta clics del usuario.
    Su única función en esta arquitectura es manejar la omisión del video de saludo.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.saludo_video_callback = None
        self.media_player = None
        self.saludo_video = None


    def mousePressEvent(self, event):
        """
        Si se está reproduciendo el video de saludo, lo omite.
        El resto de clics son ignorados o manejados por los botones invisibles.
        """
        if self.media_player and self.saludo_video:
            current_video = self.media_player.source().toString()
            # Comparamos si el video actual es el de saludo
            if current_video == QUrl.fromLocalFile(self.saludo_video).toString():
                if self.saludo_video_callback:
                    self.saludo_video_callback()
                return

        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    mostrar_texto_signal = pyqtSignal(str) 

    def __init__(self):
        super().__init__()  
        self.mostrar_texto_signal.connect(self.mostrar_texto_modal)
        
        # Inicialmente no hay personaje seleccionado.
        self.name_folder = None 
        
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        
        self.main_view = self.create_main_view()

        self.stack.addWidget(self.main_view)
        # Iniciar directamente en la vista principal con el video de "inicio.mp4"
        self.stack.setCurrentWidget(self.main_view) 

        # Variables de control
        self.reproducir_saludo = True
        self.loop_escucha = False
        self.video_queue = queue.Queue()
        self.interactuar_activo = False

        # Objetos para el patrón Worker y Thread
        self.worker: TranscripcionWorker | None = None
        self.thread: QThread | None = None

        # Cargar el video de inicio de una vez (usando una ruta temporal si es necesario)
        # Nota: La ruta de 'inicio.mp4' se asumirá que está en la base si no hay carpeta.
        self.BASE_DIR = os.path.dirname(os.path.abspath(__file__))
        self.INITIAL_VIDEO = os.path.join(self.BASE_DIR, 'miranda', "inicio.mp4") # Video de bienvenida/selección
        self.play_video(self.INITIAL_VIDEO, loop=True)

    def enable_kiosk_mode(self, hide_cursor: bool = False):
        """
        Activar modo kiosco: sin bordes y pantalla completa.
        Llamar a self.enable_kiosk_mode() desde __init__ o después de crear la ventana.
        """
        # Quitar bordes/decoration y mantener encima
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        # Aplicar los flags (reaplica flags)
        self.setWindowFlags(self.windowFlags())
        # Pantalla completa
        self.showFullScreen()
        # Opcional: ocultar cursor
        if hide_cursor:
            from PyQt6.QtGui import QCursor
            QApplication.setOverrideCursor(QCursor(Qt.CursorShape.BlankCursor))

    def on_character_selected(self, folder_name): 
        """
        Establece la carpeta del personaje, carga las rutas y activa la interacción.
        """
        # Solo se inicia la interacción la primera vez o si se cambia de personaje
        is_initial_selection = (self.name_folder is None)
        print(f'Funcionando with {folder_name}') 

        # 1. Establecer carpeta y actualizar rutas
        self.name_folder = folder_name
        set_carpeta(folder_name)
        set_video_folder(folder_name)
        self.update_video_paths() # Esto carga self.SALUDO_VIDEO y el resto
        
        logging.info(f"Personaje seleccionado/cambiado a: {folder_name}")

        # 2. Iniciar la interacción
        if is_initial_selection or self.isVisible(): 
            # Inicia el flujo de saludo/escucha 
            self.selection_overlay.btn_left.setEnabled(False)
            self.selection_overlay.btn_right.setEnabled(False)
            self.start_interaction() 


    def create_main_view(self):
        """Configura la vista principal de la ventana."""
        main_widget = QWidget() 
        main_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        main_layout = QVBoxLayout(main_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0) 

        self.setWindowTitle("Interfaz PyQt6 - Interacción Directa")
        self.setGeometry(0, 0, 1280, 720)
        
        # Configuración del reproductor de video
        self.media_player = QMediaPlayer() # Creando una instancia del reproductor 
        self.audio_output = QAudioOutput() # Creando un objeto para configurar la salida de audio
        self.media_player.setAudioOutput(self.audio_output) # Estableciendo la salida del reproductor a traves del objeto de audio 
        self.audio_output.setVolume(1.0) # Configurando el volumen al maximo  

        self.video_widget = ClickableVideoWidget()
        self.media_player.setVideoOutput(self.video_widget)
        
        self.video_widget.media_player = self.media_player 
        self.video_widget.saludo_video_callback = self.omitir_saludo
        self.media_player.mediaStatusChanged.connect(self.handle_media_status)
        
        # ------------------------------------------------------------------
        # CAMBIO CLAVE: Usamos QWidget y QGridLayout para SUPERPONER.
        # El QStackedWidget se elimina para esta función.
        # ------------------------------------------------------------------
        video_container = QWidget() 
        video_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding) 

        # Usamos QGridLayout para apilar widgets en la misma posición (0, 0)
        video_overlay_layout = QGridLayout(video_container)
        video_overlay_layout.setContentsMargins(0, 0, 0, 0)
        video_overlay_layout.setSpacing(0)
        
        # 1. Añadimos el Widget de Video
        video_overlay_layout.addWidget(self.video_widget, 0, 0)
        
        # Botones invisibles para la selección Izquierda/Derecha
        self.selection_overlay = CharacterSelectionWidget(
            # No se necesita 'parent=self.stacked_video' ahora
            callback_a=self.on_character_selected,
            callback_b=self.on_character_selected
        )
        
        # 2. Añadimos la capa de botones en la MISMA posición (0, 0)
        video_overlay_layout.addWidget(self.selection_overlay, 0, 0)
        
        # Aseguramos que el fondo de la capa de botones sea completamente transparente
        self.selection_overlay.setStyleSheet("background-color: transparent;")
        
        # La capa de selección debe estar visible por defecto para ser interactiva
        self.selection_overlay.show() 
        
        self.field_text = QTextEdit(main_widget) 
        self.field_text.setVisible(False)
        self.field_text.setAlignment(Qt.AlignmentFlag.AlignBottom)
        
        main_layout.addWidget(video_container, stretch=1) # Añadimos el contenedor de superposición
        main_layout.addWidget(self.field_text)
        
        main_widget.setLayout(main_layout)
        return main_widget 

    def get_video_path(self, filename):
        """Retorna la ruta absoluta del video según la carpeta seleccionada."""
        return get_video_path(filename) 

    def omitir_saludo(self):
        """Maneja la omisión del video de saludo."""
        logging.info("Omitiendo el video de saludo.")
        self.media_player.stop()
        self.run_interaction_start_worker()

    def start_interaction(self):
        """
        Inicia la interacción. 
        Si es la primera vez, reproduce el saludo.
        Si no, inicia el Worker.
        """
        if self.name_folder is None:
            logging.info("Esperando la selección de personaje...")
            return

        if not self.interactuar_activo:
            self.interactuar_activo = True

            if self.reproducir_saludo:
                logging.info("Reproduciendo el video de saludo.")
                self.play_video(self.SALUDO_VIDEO)
                self.reproducir_saludo = False # Desactiva el saludo para el próximo ciclo

            else:
                self.run_interaction_start_worker()

    def run_interaction_start_worker(self):
        """Configura y lanza el TranscripcionWorker en un QThread."""
        if self.thread is not None and self.thread.isRunning():
            logging.warning("El worker ya está corriendo. Ignorando el inicio.")
            return

        logging.info("Iniciando TranscripcionWorker  en QThread...")
        
        # 1. Reproducir el video de escucha
        self.loop_escucha = True
        self.play_video(self.ESCUCHA_VIDEO, loop=True)
        
        # 2. Inicializar Worker y Thread
        self.thread = QThread()
        self.worker = TranscripcionWorker(video_queue=self.video_queue) 

        # 3. Conexiones
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run_interaction_task)
        #self.worker.progreso_signal.connect(self.handle_worker_result)
        self.worker.finished_signal.connect(self.handle_worker_result)
        self.worker.error_signal.connect(self.handle_worker_error)
         
        # Conexiones de limpieza
        self.worker.finished_signal.connect(self.thread.quit) 
        self.worker.finished_signal.connect(self.worker.deleteLater) 
        self.thread.finished.connect(self.thread.deleteLater) 
        self.thread.finished.connect(self.reset_thread_references) 

        # 4. Iniciar el QThread
        self.thread.start()
        
    def reset_thread_references(self):
        """Limpia referencias para evitar errores al reusar el thread."""
        logging.info("Limpiando referencias de QThread y Worker.")
        self.thread = None
        self.worker = None

    def handle_worker_error(self, message):
        """Maneja los errores reportados por el Worker."""
        logging.error(f"Error del Worker: {message}")
        self.reset_to_initial_state()
        
    def handle_worker_result(self, nueva_ruta):
        """Recibe el resultado del Worker y actualiza la GUI o el estado."""
        logging.info(f"Resultado del Worker recibido en la GUI: {nueva_ruta}")
        
        self.loop_escucha = False
        self.media_player.stop()

        if nueva_ruta == "cerrar":
            self.close() 

        elif isinstance(nueva_ruta, str) and nueva_ruta.startswith("DOLAR::"):
            self.play_video(self.IA)  
            valor = nueva_ruta.split("::", 1)[1]
            self.mostrar_texto_modal(valor)
            return
        
        elif isinstance(nueva_ruta, str) and not nueva_ruta.lower().endswith(('.mp4', '.avi', '.mov', 'no_data')):
            self.play_video(self.IA) 
            # Lanzar GeminiWorker en un hilo aparte
            self.gemini_thread = QThread()
            self.gemini_worker = GeminiWorker(nueva_ruta)
            self.gemini_worker.moveToThread(self.gemini_thread)
            self.gemini_thread.started.connect(self.gemini_worker.run)
            self.gemini_worker.finished.connect(self.mostrar_texto_signal.emit)
            self.gemini_worker.finished.connect(self.gemini_thread.quit)
            self.gemini_worker.finished.connect(self.gemini_worker.deleteLater)
            self.gemini_thread.finished.connect(self.gemini_thread.deleteLater)
            self.gemini_worker.error.connect(self.handle_worker_error)
            self.gemini_thread.start()
            return
        

        elif nueva_ruta == "no_data" or nueva_ruta is None:
            logging.info("No se detectó audio o transcripción válida.")
            self.update_video(self.SIN_RESPUESTA_VIDEO)
            return
        else:
            self.update_video(nueva_ruta)

    def mostrar_texto_modal(self, texto, segundos=15):
        def show_dialog():
            dialog = QDialog(self) 

            # --- Configuración Base ---
            # 1. Elimina borde y barra de título
            dialog.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            # 2. Permite fondo transparente para que se vea la sombra
            dialog.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground) 
            
            # --- CÁLCULO DE ANCHO (100% - Margen) ---
            main_rect = self.geometry() 
            horizontal_margin = 45 # 20px a la izquierda, 20px a la derecha
            target_width = main_rect.width() - horizontal_margin

            # --- Configuración del Texto ---
            line_height = "1.5em"  # Aumento el interlineado para mejor lectura
            html_text = f"<p style='line-height: {line_height}; text-align: center;'>{texto}</p>"
            layout = QVBoxLayout(dialog)

            label = QLabel(html_text)
            label.setWordWrap(True) 
            #label.setMaximumWidth(600)  # Un ancho más moderado mejora la lectura en modales
            layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize) 
            label.setAlignment(Qt.AlignmentFlag.AlignCenter) 
            
            # AJUSTE CLAVE: Fijamos el ancho del label al ancho de la ventana principal menos el margen.
            label.setFixedWidth(target_width) 
            layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize) 
            label.setAlignment(Qt.AlignmentFlag.AlignCenter) 

            # --- QSS Mejorado (La clave de la estilización) ---
            label.setStyleSheet("""
                QLabel {
                    /* Fondo semitransparente oscuro pero visible */
                    background-color: rgba(30, 30, 30, 0.95);  

                    /* Color de texto vibrante */
                    color: #FFFFFF;

                    /* Fuente más grande y negrita, si lo permite tu sistema */
                    font-family: 'Segoe UI', 'Helvetica', 'Arial', sans-serif; 
                    font-size: 30px; 
                    font-weight: bold; 

                    /* Esquinas redondeadas suaves */
                    border-radius: 18px; 

                    /* Relleno más generoso */
                    padding: 30px 40px; 

                }
            """)

            # El QDialog debe tener su propio estilo para asegurar la transparencia total
            dialog.setStyleSheet("QDialog { background-color: transparent; padding: 10px;}")

            layout.addWidget(label)
            dialog.setLayout(layout)
            dialog.setModal(True)

            dialog.adjustSize()

            # --- Posicionamiento y Animación (Fade In) ---
            
            # POSICIÓN X: 20px de margen izquierdo (horizontal_margin // 2)
            new_x = main_rect.x() + (horizontal_margin // 2)  

            # POSICIÓN Y: 50px de margen inferior
            new_y = main_rect.y() + main_rect.height() - dialog.height() - 20

            dialog.move(int(new_x), int(new_y))

            # Animación de entrada (Fade In)
            # --- FIX: Almacenar la animación como atributo del diálogo (dialog.fade_in_animation)
            # Esto evita que el objeto sea destruido por el garbage collector
            dialog.fade_in_animation = QPropertyAnimation(dialog, b"windowOpacity")
            dialog.fade_in_animation.setDuration(600) 
            dialog.fade_in_animation.setStartValue(0.0)
            dialog.fade_in_animation.setEndValue(1.0)
            
            try:
                dialog.fade_in_animation.setEasingCurve(QEasingCurve.Type.OutQuad)
            except AttributeError:
                dialog.fade_in_animation.setEasingCurve(QEasingCurve.OutQuad)
            
            dialog.fade_in_animation.start()

            dialog.show()

            def reiniciar_interaccion(): 
                print("Reiniciando desde la modal")
                self.interactuar_activo = False
                self.reproducir_saludo = False
                self.start_interaction() 

            # Animación de salida (Fade Out) antes de cerrarse
            def start_fade_out():
                # FIX 2: Persistencia de la animación de salida (La clave para que se cierre)
                # Almacenar la animación de salida como atributo del diálogo
                dialog.fade_out_animation = QPropertyAnimation(dialog, b"windowOpacity")
                dialog.fade_out_animation.setDuration(600)
                dialog.fade_out_animation.setStartValue(1.0)
                dialog.fade_out_animation.setEndValue(0.0)
                dialog.fade_out_animation.setEasingCurve(QEasingCurve.Type.InQuad)

                # Conectar la señal finished de la animación al cierre del diálogo
                # Cuando la animación termina, se llama a dialog.accept(), que a su vez llama a reiniciar_interaccion.
                dialog.fade_out_animation.finished.connect(dialog.accept) 
                dialog.fade_out_animation.start()

            dialog.finished.connect(reiniciar_interaccion)
            # FIX 3: Persistencia del QTimer que inicia la animación de salida
            dialog.exit_timer = QTimer(dialog)
            dialog.exit_timer.setSingleShot(True)
            dialog.exit_timer.timeout.connect(start_fade_out)
            dialog.exit_timer.start(segundos * 1000)
            
        QTimer.singleShot(3500, show_dialog)

    def update_video(self, nueva_ruta):
        """Actualiza la fuente del video y comienza a reproducir."""
        try:
            if not os.path.exists(nueva_ruta):
                raise FileNotFoundError(f"El archivo de video no existe: {nueva_ruta}")

            self.media_player.setSource(QUrl.fromLocalFile(nueva_ruta))
            self.media_player.play()
        except Exception as e:
            logging.error(f"Error al preparar la transición del video: {e}") 

    def play_video(self, video_path, loop=False):
        """Reproduce un video en el reproductor."""
        try:
            if not os.path.exists(video_path):
                raise FileNotFoundError(f"El archivo de video no existe: {video_path}")

            logging.info(f"Reproduciendo video: {video_path}")
            self.media_player.setSource(QUrl.fromLocalFile(video_path))
            self.media_player.play()
        except Exception as e:
            logging.error(f"Error al reproducir el video: {e}")


    def handle_media_status(self, status):
        """Maneja el estado del reproductor multimedia."""
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            current_video = self.media_player.source().toString()

            # Bucle para el video de escucha e inicial
            if self.loop_escucha and current_video == QUrl.fromLocalFile(self.ESCUCHA_VIDEO).toString():
                self.media_player.play()  
                return
            elif current_video == QUrl.fromLocalFile(self.INITIAL_VIDEO).toString():
                self.media_player.play() 
                return
            
            # Lógica para video de conocimientos (se asume que debe reiniciar la interacción)
            elif current_video == QUrl.fromLocalFile(self.CONOCIMIENTO).toString() :
                self.reproducir_saludo = False
                self.interactuar_activo = False
                self.start_interaction()  
                return 
         
            else:
                # Cualquier otro video que termina (despedida, respuesta, sin respuesta)
                self.on_video_end() 

    def on_video_end(self):
        """Maneja el evento cuando un video de respuesta termina."""
        current_video = self.media_player.source().toString()
        self.loop_escucha = False
        
        # 1. Lógica de Reset (para despedida/sin respuesta)
        if current_video == QUrl.fromLocalFile(self.SIN_RESPUESTA_VIDEO).toString() or \
           current_video == QUrl.fromLocalFile(self.DESPEDIDA).toString():
            self.reset_to_initial_state()
            return 
        
        elif current_video == QUrl.fromLocalFile(self.IA).toString(): 
            self.play_video(self.ANALIZANDO, loop=True)
            return
        # 2. Reiniciar la interacción para el siguiente ciclo
        #elif not self.interactuar_activo:
        #    self.interactuar_activo = False
        #    self.reproducir_saludo = False
        #    self.start_interaction() 
        #    return
        
        # 3. Si es un video de respuesta, reiniciar la interacción
        elif not current_video == QUrl.fromLocalFile(self.INITIAL_VIDEO).toString():
            logging.info("Un video de respuesta ha terminado. Reiniciando interacción.") 
            self.interactuar_activo = False
            self.reproducir_saludo = False
            self.start_interaction()
    
    def reset_to_initial_state(self):
        """Restaura la aplicación al estado inicial (solo el video inicial)."""
        logging.info("Reiniciando la aplicación al estado inicial...")
        # Volvemos a reproducir el video de inicio.
        # Si el usuario no ha seleccionado personaje, usa la ruta base de "inicio.mp4"
        self.play_video(self.INITIAL_VIDEO, loop=True) 

        self.selection_overlay.btn_left.setEnabled(True)
        self.selection_overlay.btn_right.setEnabled(True)
        self.interactuar_activo = False
        self.reproducir_saludo = True


    def update_video_paths(self):
        """Actualiza las rutas de video después de seleccionar una carpeta."""
        # Rutas absolutas de los videos. Asume que get_video_path utiliza self.name_folder
        self.ESCUCHA_VIDEO = self.get_video_path("escucha.mp4")
        self.SALUDO_VIDEO = self.get_video_path("saludo.mp4")
        self.SIN_RESPUESTA_VIDEO = self.get_video_path("sinrespuesta.mp4")
        self.DESPEDIDA = self.get_video_path("despedida.mp4") 
        self.IA = self.get_video_path('IA.mp4')
        self.CONOCIMIENTO = self.get_video_path("conocimientos.mp4")
        self.HISTORIA = self.get_video_path("historia.mp4")
        self.CULTURA = self.get_video_path("cultura.mp4")
        self.LUGARES = self.get_video_path("lugares.mp4")
        self.POLITICA = self.get_video_path("politica.mp4")
        self.TRANSPORTE = self.get_video_path("transportes.mp4")
        self.GENERAL = self.get_video_path("general.mp4") 
        self.ANALIZANDO = self.get_video_path("analizando.mp4")
        
        # Rutas de imagenes
        self.HISTORIAIMG = os.path.join(self.BASE_DIR, "img", "historia.JPG")
        # ... (otras rutas de imagen)
        self.CULTURAIMG = os.path.join(self.BASE_DIR, "img", "cultura.JPG")
        self.LUGARESIMG = os.path.join(self.BASE_DIR, "img", "lugares.JPG")
        self.POLITICAIMG = os.path.join(self.BASE_DIR, "img", "politica.JPG")
        self.TRANSPORTEIMG = os.path.join(self.BASE_DIR, "img", "transporte.JPG")
        self.GENERALIMG = os.path.join(self.BASE_DIR, "img", "general.JPG")

        self.video_to_image = {
            self.HISTORIA: self.HISTORIAIMG, 
            self.POLITICA: self.POLITICAIMG,
            self.GENERAL: self.GENERALIMG,
            self.LUGARES: self.LUGARESIMG,
            self.CULTURA: self.CULTURAIMG,
            self.TRANSPORTE: self.TRANSPORTEIMG,
        }
        # Actualizamos el widget de video con la nueva ruta de saludo
        self.video_widget.saludo_video = self.SALUDO_VIDEO


if __name__ == "__main__":
    app = QApplication(sys.argv)

    try:
        # Intenta cargar el archivo de estilos
        style_file = QFile("styles.qss")
        if style_file.open(QFile.OpenModeFlag.ReadOnly | QFile.OpenModeFlag.Text):
            stream = QTextStream(style_file)
            stylesheet = stream.readAll()
            app.setStyleSheet(stylesheet)
            style_file.close()
    except Exception as e:
        print(f"Advertencia: No se pudo cargar el archivo de estilos: {e}")
        
    window = MainWindow() 
    # Opción A: mostrar en kiosco desde aquí
    window.enable_kiosk_mode(hide_cursor=False)
    #window.show()
    sys.exit(app.exec())
