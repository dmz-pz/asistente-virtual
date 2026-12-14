import speech_recognition as sr
import time
import os
import re

#from datos_sqlite import respuesta_inteligente, encontrar_categoria_por_similitud_mejorada
from datos_sqlite import respuesta_inteligente, encontrar_categoria_por_similitud_mejorada
from rutas import get_video_path
from dolar import obtener_tasa_dolar, obtener_tasa_eur 

def es_pregunta_valida(texto):
    """
    Verifica si el texto de la transcripción es una pregunta o una frase
    que requiere una respuesta, basándose en la longitud y la puntuación.
    """
    # Eliminar espacios en blanco al inicio y final
    texto = texto.strip()
    
    # Lista de palabras o frases comunes que indican una pregunta
    palabras_pregunta = [
        "qué", "quién es", "cómo se", "cuándo fue", "dónde", "por qué", 
        "cuál es", "cuánto", "me puedes", "¿", "?, cuáles, cuentame", "sabes sobre", "que sabes", "hablame sobre"
    ]
    
    # Comprobar si la frase es lo suficientemente larga
    if len(texto.split()) < 3:
        return False

    # Comprobar si termina con un signo de interrogación
    if texto.endswith('?'):
        return True
    
    # Comprobar si contiene una palabra clave de pregunta
    for palabra in palabras_pregunta:
        if re.search(r'\b' + re.escape(palabra) + r'\b', texto.lower()):
            return True

    return False

def capturar_y_transcribir(video_queue=None):
    """
    Captura audio, transcribe en tiempo real y verifica palabras clave.
    Si se detecta una palabra clave, detiene la captura y procesa la respuesta.
    """
    global LISTENING, AUDIO_BUFFER, TRANSCRIPTION
    respuesta = None
    r = sr.Recognizer() 
    
    # Aumentar umbral de pausa para evitar cortes si el usuario hace pausas cortas.
    r.pause_threshold = 1.2
    r.non_speaking_duration = 1.0
    # Aumentar la energía necesaria para que se considere voz (si hay ruido).
    # Este valor debe ser ajustado en pruebas. Un valor entre 500 y 1000 puede ser un buen inicio.
    r.energy_threshold = 600
    AUDIO_BUFFER = []
    TRANSCRIPTION = ""
    LISTENING = True
    tiempo_inicio = time.time()  # Registrar el tiempo de inicio
    tiempo_limite = 30 # Tiempo límite en segundos 

    print("Iniciando captura y transcripción de audio...")
    with sr.Microphone() as source:
        # **PASO 1: Calibración obligatoria para limpieza**
        #print("Calibrando micrófono (1 segundo) para ruido ambiente...")
        #try:
        #    r.adjust_for_ambient_noise(source)
        #    print("Calibración completa.")
        #except Exception as e:
        #    print(f"Error durante la calibración: {e}. Usando configuración por defecto.")

        while LISTENING:
            try:
                tiempo_actual = time.time()
                if tiempo_actual - tiempo_inicio > tiempo_limite:
                    print("Tiempo límite alcanzado sin detectar palabras clave. Finalizando interacción.")
                    LISTENING = False
                    if video_queue:
                        SIN_RESPUESTA_VIDEO = get_video_path("sinrespuesta.mp4")
                        video_queue.put(SIN_RESPUESTA_VIDEO)
                    return

                print("Escuchando...")
                #audio_data = r.record(source, duration=4)
                audio_data = r.listen(source,  phrase_time_limit=10)
                AUDIO_BUFFER.append(audio_data)

                if audio_data is None or len(audio_data.frame_data) == 0:
                    print("No se detectó sonido en el segmento.")
                    continue

                try:
                    text = r.recognize_google(audio_data, language='es-VE')
                    TRANSCRIPTION += text + " "
                    
                    palabras = TRANSCRIPTION.split()
                    #if len(palabras) > 25:
                    #    TRANSCRIPTION = " ".join(palabras[-25:])
                    print(f"Transcripción parcial: {TRANSCRIPTION}")

                    if len(palabras) > 1:
                        categoria, subcategoria = encontrar_categoria_por_similitud_mejorada(TRANSCRIPTION)
                        
                        if categoria and subcategoria:
                            print(f"Palabra clave detectada: '{subcategoria}'. Deteniendo la escucha.")
                            LISTENING = False
                            break 

                        # AHORA APLICAMOS LA LÓGICA DE VALIDACIÓN DE PREGUNTA
                        elif es_pregunta_valida(TRANSCRIPTION.lower()): 
                            print("Transcripción validada como pregunta. Pasando a Gemini.") 
                            LISTENING = False 
                            #video_ia = get_video_path('IA.mp4') 
                            #if video_queue: 
                            #    video_queue.put(video_ia) 
                            respuesta = TRANSCRIPTION.lower()
                            break
                        else:
                            print("Transcripción no es una pregunta. Volviendo a escuchar.")
                            TRANSCRIPTION = ''
                            continue
                    else:
                        TRANSCRIPTION = ''
                        continue
                except sr.UnknownValueError:
                    print("No se pudo entender el audio en un segmento.")
                except sr.RequestError as e:
                    print(f"Error al solicitar resultados de Google Speech Recognition: {e}")
                    break
            except sr.WaitTimeoutError:
                print("Excedió el límite de tiempo sin detectar sonido.")
                LISTENING = False
                if video_queue:
                    SIN_RESPUESTA_VIDEO = get_video_path("sinrespuesta.mp4")
                    return video_queue.put(SIN_RESPUESTA_VIDEO)
            except Exception as e:
                print(f"Error al capturar audio: {e}")
                LISTENING = False
                break

    print(f"\nTranscripción final: {TRANSCRIPTION}")
    
    if respuesta:
        if video_queue:  
            video_queue.put(respuesta)
            print('Enviando respuesta')
    elif categoria == 'tasa_dolar' or categoria == 'tasa_euro':
        if categoria == 'tasa_dolar': 
            tasa_dolar = str(obtener_tasa_dolar()) 
            if video_queue: 
                video_queue.put(f"DOLAR::{tasa_dolar}.BS") 
        else: 
            tasa_euro = str(obtener_tasa_eur()) 
            if video_queue: 
                video_queue.put(f"DOLAR::{tasa_euro}.BS")  

    else:
        ruta_video = respuesta_inteligente(TRANSCRIPTION.lower())
        if video_queue:
            video_queue.put(ruta_video)
        print(f"Ruta del video procesada: {ruta_video}")
