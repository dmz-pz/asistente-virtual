# Asistente Virtual Histórico-Cultural (Guaicaipuro y Miranda)

Sistema de kiosco interactivo por voz enfocado en la historia, cultura, símbolos patrios y datos locales del **Municipio Guaicaipuro (Los Teques)**, el **Estado Miranda** y **Venezuela**, protagonizado por el **Cacique Guaicaipuro** y **Francisco de Miranda**.

Este repositorio contiene **dos ediciones funcionales** del proyecto:

1. **Edición Escritorio Clásica Mejorada (`raíz del repositorio` — PyQt6 + Videos `.mp4`):**
   Mantiene la reproducción de los videos originales `.mp4`, incorporando un **filtro acústico anti-ruido para plazas públicas**, **detector espectral de voz cercana (VAD)**, **buscador fonético venezolano + RapidFuzz** sobre los 133 videos y **lectura por voz (Edge-TTS)** en las respuestas abiertas de IA y tasas oficiales.
2. **Edición Web 2.0 sin Videos (`web_kiosk/` — FastAPI + Avatar 2D Reactivo a 60 FPS):**
    Evolución web autónoma optimizada para **Raspberry Pi 4 Modelo B** (`http://localhost:8000` o servidor central) que elimina la dependencia de archivos `.mp4`, animando en tiempo real los retratos de Guaicaipuro y Miranda con sincronización labial (*lip-sync*), memoria RAG en SQLite y panel de administración `/admin`.

---

## 📦 Guía Rápida para Continuar en Otro Equipo (Casa / Nueva PC)

Por buenas prácticas, Git ignora entornos virtuales (`.indio/`, `.venv/`), credenciales (`config.ini`, `.env`) y archivos pesados (`*.mp4`). Al clonar o llevar el proyecto a otro equipo ten en cuenta:

| Componente | ¿Viaja en `git clone`? | Qué necesitas en el otro equipo |
| :--- | :---: | :--- |
| **Código fuente PyQt6 y Web** | ✅ Sí | Nada adicional |
| **Bases SQLite (`indio.db` y `web_kiosk/data/knowledge.db`)** | ✅ Sí | Ya incluyen los ~140 temas y transcripciones |
| **Retratos HD del Avatar Web (`*.png`)** | ✅ Sí | `web_kiosk/` funciona **100% sin copiar los `.mp4`** |
| **Carpetas `guaicaipuro/*.mp4` y `miranda/*.mp4`** | ❌ No (pesados) | Cópialas por USB/Drive a la raíz **solo si vas a ejecutar la versión PyQt6 (`indio_qt6.py`)** |
| **Archivos `.env` y `config.ini`** | ❌ No (privados) | Copia `.env.example` → `.env` y `config.ini.example` → `config.ini` |

---

## 🖥️ Edición 1: Kiosco Escritorio PyQt6 + Videos `.mp4` (Raíz)

### Cómo funciona el flujo actual

```mermaid
flowchart TD
    A["Pantalla Inicial en Bucle (inicio.mp4)"] -->|"Toque Izquierda (Miranda) o Derecha (Guaicaipuro)"| B["Saludo Completo (saludo.mp4)"]
    B --> C["Bucle de Escucha (escucha.mp4) + TranscripcionWorker"]
    C --> D["Filtro Acustico de Plaza (audio_plaza_filter.py)"]
    D -->|"1. Pasa-banda 120-3800 Hz (elimina motores y viento)<br/>2. VAD Espectral + SNR +6 dB (ignora voces lejanas)<br/>3. Sustraccion espectral (noisereduce) + AGC"| E["Transcripcion STT"]
    E -->|"Whisper con vocabulario local (si hay GROQ_API_KEY)<br/>o Google Speech es-VE"| F["Resolucion Unificada (transcripcion_audio3.py)"]
    F -->|"Match fonetico / difuso"| G["Reproduce Video .mp4 Correspondiente"]
    F -->|"Consulta Dolar / Euro"| H["IA.mp4 -> Modal + Voz Edge-TTS con Tasa BCV/EUR"]
    F -->|"Pregunta abierta sin .mp4"| I["IA.mp4 -> Gemini + Modal con Voz Edge-TTS"]
    G --> C
    H --> C
    I --> C
```

### Archivos principales de la Edición PyQt6
* `indio_qt6.py` — Interfaz gráfica fullscreen para kiosco en PyQt6: selector táctil invisible izquierda/derecha sobre `inicio.mp4`, saludo obligatorio completo, indicador visual del estado del micrófono y ventana modal animada acompañada de voz neuronal TTS.
* `audio_plaza_filter.py` — Pipeline DSP en tiempo real para exteriores: filtro Butterworth de 4to orden (`120–3800 Hz`), detector de actividad vocal por formantes/planitud espectral con compuerta dinámica sobre el piso de ruido de la plaza, *pre-roll* de 0.5s, limpieza con `noisereduce` y transcripción (Whisper vía Groq o Google Speech `es-VE`).
* `datos_sqlite.py` — Motor de búsqueda sobre `indio.db` con **clave fonética del español venezolano** (absorbe confusiones `b/v`, `s/c/z`, `y/ll`, `g/j`, `qu/k`, `h` muda, `th→t` como *"fari freya"* → `farith.mp4` o *"gender alcala"* → `alcala.mp4`), similitud difusa con `RapidFuzz`, ponderación IDF sobre el guion de cada video y distinción automática entre 1ra persona (*"tu esposa"*) y 3ra persona (*"biografía de Bolívar"*).
* `transcripcion_audio3.py` — Orquesta la captura limpia y resuelve en una sola pasada comandos especiales, tasas, videos `.mp4` o desvío a Gemini.
* `Worker.py` — Hilos `QThread` desacoplados (`TranscripcionWorker`, `GeminiWorker` y `TTSOnlyWorker` con caché de audios `edge-tts`).
* `dolar.py` y `gemini_integration.py` — Consultas con *timeouts* seguros y lectura de claves desde `.env`.
* `probar_filtro_y_buscador.py` — Suite de pruebas matemáticas del filtro de ruido (-34 dB en graves / -30 dB en agudos), 21 pruebas fonéticas y modo interactivo con micrófono real (`--mic`).

### Instalación y ejecución en otro equipo (Edición PyQt6)

1. Crear entorno virtual e instalar dependencias:
   ```powershell
   python -m venv .indio
   .\.indio\Scripts\activate
   pip install --upgrade pip
   pip install -r requirements.txt
   ```
   *(Nota: asegúrate de copiar las carpetas `guaicaipuro/` y `miranda/` con los `.mp4` dentro de la raíz del proyecto).*

2. Crear archivos de configuración local:
   ```powershell
   copy config.ini.example config.ini
   copy .env.example .env
   ```

3. Ejecutar pruebas de diagnóstico (sin abrir la interfaz completa):
   ```powershell
   # Prueba automática del filtro DSP y 21 casos fonéticos ruidosos:
   .\.indio\Scripts\python.exe probar_filtro_y_buscador.py

   # Prueba hablando en vivo por tu micrófono (genera muestra_limpia_plaza.wav):
   .\.indio\Scripts\python.exe probar_filtro_y_buscador.py --mic --personaje guaicaipuro
   ```

4. Iniciar el kiosco PyQt6:
   ```powershell
   .\.indio\Scripts\python.exe indio_qt6.py
   ```

---

## 🌐 Edición 2: Kiosco Web 2.0 con Avatar 2D Reactivo (`web_kiosk/`)

Diseñada para no depender de archivos `.mp4` y correr de forma autónoma a **60 FPS en una Raspberry Pi 4 Modelo B** (`http://localhost:8000`) o desde un servidor central.

### Cómo funciona
1. **Captura en navegador con corte automático por silencio (`frontend/js/audio_vad.js`):** Graba la pregunta del visitante y detecta cuándo termina de hablar sin depender de las llaves privadas de Chrome (100% compatible con Chromium en Raspberry Pi OS).
2. **Memoria RAG ultraligera (`backend/services/rag_service.py` + `data/knowledge.db`):** Base SQLite con índice `FTS5` insensible a acentos poblada con **140 temas** (consolidados y transcritos automáticamente desde los `.mp4` mediante `scripts/migrate_mp4_to_knowledge.py`). No requiere PyTorch (~50 MB de RAM).
3. **Cerebro y Voz Modular (`llm_service.py` + `tts_service.py`):** Responde con los datos locales verificados, tasa oficial BCV en vivo y Gemini (`gemini-2.5-flash` en primera persona cuando `GEMINI_API_KEY` está activa). Sintetiza la voz con **Edge-TTS** (costo $0, con caché SHA-256 en disco) e incluye conector listo para **ElevenLabs**.
4. **Avatar 2D Reactivo en Canvas (`frontend/js/avatar_engine.js`):** Anima a 60 FPS tanto el **Retrato Real HD** de Guaicaipuro y Miranda como un **Modo Ilustrado Vectorial 2D**, moviendo mandíbula/labios en tiempo real según las frecuencias del audio (`Web Audio API`), con parpadeo orgánico y respiración.
5. **Panel Web de Administración (`/admin`):** Permite crear, editar o borrar preguntas y respuestas desde el navegador (PIN por defecto: `1234`) sin volver a grabar videos.

### Instalación y ejecución en otro equipo (Edición Web)

```powershell
cd web_kiosk
python -m venv .venv
.\.venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
copy .env.example .env

# Iniciar servidor local en http://localhost:8000
.\.venv\Scripts\uvicorn.exe backend.main:app --host 0.0.0.0 --port 8000
```
*(En Windows también puedes abrirlo con doble clic en `web_kiosk/run_local.bat` una vez creado `.venv`).*

* **Interfaz del Kiosco:** `http://localhost:8000`
* **Panel Administrativo:** `http://localhost:8000/admin`

### Despliegue en Raspberry Pi 4 Modelo B
Copia únicamente la carpeta `web_kiosk/` a la Raspberry Pi y ejecuta:
```bash
cd ~/web_kiosk
bash deploy/rpi/install_rpi.sh
bash deploy/rpi/start_kiosk.sh
```

---

## 🔑 Variables de Entorno Opcionales (`.env` y `web_kiosk/.env`)

* `GEMINI_API_KEY`: Clave de Google AI Studio para responder preguntas abiertas fuera de la base local. Si se deja vacía, el asistente sigue respondiendo con precisión todos los temas registrados localmente y la tasa del dólar.
* `GROQ_API_KEY` *(en `.env` raíz)*: Clave gratuita opcional de Groq para activar `whisper-large-v3-turbo` con diccionario de nombres propios de Los Teques/Guaicaipuro en el kiosco de plaza (si está vacía usa Google Speech `es-VE`).
* `TTS_PROVIDER` *(en `web_kiosk/.env`)*: `edge` (por defecto, gratuito) o `elevenlabs` (configurando `ELEVENLABS_API_KEY`).
* `ADMIN_PIN` *(en `web_kiosk/.env`)*: PIN de acceso a `/admin` (`1234` por defecto).
