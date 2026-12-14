# Asistente Histórico-Cultural Web Kiosk (Guaicaipuro y Miranda)

Versión Web 2.0 diseñada para operar sin depender de archivos de video `.mp4`, optimizada para **Raspberry Pi 4 Modelo B** en modo kiosco autónomo (`http://localhost:8000`) o en servidor central.

## Características Principales
- **Avatar 2D Reactivo a 60 FPS (`HTML5 Canvas` + `Web Audio API`):** Parpadeo orgánico, respiración, gestos por estado (*reposo*, *escuchando*, *pensando*, *hablando*) y sincronización labial (*lip-sync* por bandas de frecuencia/visemas) con **0 ms de latencia** y consumo mínimo de GPU en Raspberry Pi 4.
- **Memoria Histórica Local Ultraligera (RAG en SQLite FTS5):** Sin PyTorch ni modelos pesados en RAM. Incluye la información migrada y transcrita desde tus videos `.mp4` originales. Funciona incluso si aún no configuras una API Key de Gemini.
- **Cerebro Conversacional con Gemini (`gemini-2.5-flash`):** Responde cualquier pregunta cultural o histórica en primera persona como el **Cacique Guaicaipuro** o **Francisco de Miranda**, priorizando siempre los datos locales verificados de tu SQLite.
- **Voz Neuronal Modular ($0 con Edge-TTS + Conector listo para ElevenLabs):** Incluye caché en disco SHA-256 para que los saludos y preguntas repetidas suenen instantáneamente.
- **Panel de Administración Web (`/admin`):** Permite agregar, corregir o actualizar datos (ej. nuevas autoridades, eventos o biografías) desde el navegador sin volver a grabar videos.

---

## 1. Probar en Windows (Tu PC actual)

Haz doble clic en `run_local.bat` o ejecuta en terminal dentro de `web_kiosk/`:

```powershell
.\.venv\Scripts\uvicorn.exe backend.main:app --host 0.0.0.0 --port 8000
```

Luego abre:
- **Kiosco Interactivo:** `http://localhost:8000`
- **Panel de Administración:** `http://localhost:8000/admin` (PIN por defecto: `1234`)

---

## 2. Configurar Gemini IA o ElevenLabs (`.env`)

Copia `.env.example` a `.env` y edita:

- **Para activar respuestas abiertas con Gemini (capa gratuita):**
  ```env
  GEMINI_API_KEY=tu_clave_de_google_ai_studio
  ```
- **Para cambiar de Edge-TTS gratuito a ElevenLabs en el futuro:**
  ```env
  TTS_PROVIDER=elevenlabs
  ELEVENLABS_API_KEY=tu_clave_de_elevenlabs
  ELEVENLABS_VOICE_GUAICAIPURO=id_voz_guaicaipuro
  ELEVENLABS_VOICE_MIRANDA=id_voz_miranda
  ```

---

## 3. Re-ejecutar el Script de Transcripción de `.mp4` (Opcional)

La base de datos `data/knowledge.db` ya se entrega poblada con tus temas migrados y transcritos. Si agregas nuevos `.mp4` a `../guaicaipuro/` o `../miranda/` y quieres importarlos:

```powershell
.\.venv\Scripts\python.exe scripts\migrate_mp4_to_knowledge.py
```

---

## 4. Despliegue en Raspberry Pi 4 Modelo B

Copia únicamente la carpeta `web_kiosk/` a tu Raspberry Pi (¡ya no necesitas copiar los cientos de megas de `.mp4`!) y ejecuta:

```bash
cd ~/web_kiosk
bash deploy/rpi/install_rpi.sh
bash deploy/rpi/start_kiosk.sh
```
