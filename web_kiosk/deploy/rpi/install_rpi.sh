#!/usr/bin/env bash
# Instalador rápido en Raspberry Pi 4 Modelo B (Raspberry Pi OS Bookworm / Bullseye 64-bit)
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
echo "=== Instalando Asistente Web Kiosk en: ${APP_DIR} ==="

sudo apt-get update
sudo apt-get install -y python3-venv python3-pip ffmpeg unclutter curl

cd "${APP_DIR}"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Archivo .env creado desde .env.example (recuerda configurar GEMINI_API_KEY si deseas IA abierta)."
fi

chmod +x "${APP_DIR}/deploy/rpi/start_kiosk.sh"

# Configurar servicio systemd ajustando usuario y ruta actual
SERVICE_TMP="/tmp/indio-kiosk.service"
sed -e "s|User=pi|User=${USER}|g" \
    -e "s|/home/pi/web_kiosk|${APP_DIR}|g" \
    "${APP_DIR}/deploy/rpi/indio-kiosk.service" > "${SERVICE_TMP}"

sudo mv "${SERVICE_TMP}" /etc/systemd/system/indio-kiosk.service
sudo systemctl daemon-reload
sudo systemctl enable indio-kiosk.service
sudo systemctl restart indio-kiosk.service

echo "=== Backend activo en http://localhost:8000 ==="
echo "Para abrir la pantalla de kiosco ejecuta: ${APP_DIR}/deploy/rpi/start_kiosk.sh"
