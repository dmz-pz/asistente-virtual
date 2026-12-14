@echo off
cd /d "%~dp0"
if not exist ".env" (
  copy ".env.example" ".env" >nul
)
echo Iniciando Asistente Historico-Cultural Web Kiosk en http://localhost:8000 ...
start "" "http://localhost:8000"
".venv\Scripts\uvicorn.exe" backend.main:app --host 0.0.0.0 --port 8000
