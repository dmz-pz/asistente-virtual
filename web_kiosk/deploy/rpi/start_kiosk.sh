#!/usr/bin/env bash
# Script de arranque en pantalla completa para Raspberry Pi 4 Modelo B (Raspberry Pi OS)
set -e

KIOSK_URL="${KIOSK_URL:-http://localhost:8000}"

# Desactivar salvapantallas y apagado de monitor X11
if command -v xset >/dev/null 2>&1; then
  xset s off || true
  xset -dpms || true
  xset s noblank || true
fi

# Ocultar cursor del ratón tras inactividad si unclutter está instalado
if command -v unclutter >/dev/null 2>&1; then
  unclutter -idle 3 -root &
fi

# Esperar hasta que el servidor local FastAPI responda
echo "Esperando al servidor del asistente en ${KIOSK_URL}..."
for i in $(seq 1 30); do
  if curl -fsS "${KIOSK_URL}/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

CHROMIUM_BIN="chromium-browser"
if ! command -v "${CHROMIUM_BIN}" >/dev/null 2>&1; then
  CHROMIUM_BIN="chromium"
fi

# --use-fake-ui-for-media-stream concede permiso automático al micrófono REAL sin ventana emergente
# --autoplay-policy=no-user-gesture-required permite que el saludo hablado suene sin bloqueo
exec "${CHROMIUM_BIN}" \
  --kiosk \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --autoplay-policy=no-user-gesture-required \
  --use-fake-ui-for-media-stream \
  --enable-gpu-rasterization \
  --check-for-update-interval=31536000 \
  "${KIOSK_URL}"
