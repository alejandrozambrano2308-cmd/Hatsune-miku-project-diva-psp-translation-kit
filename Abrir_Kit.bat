@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Project DIVA (PSP) - Translation Kit

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3 no esta instalado o no esta en el PATH.
    echo Descargalo desde https://www.python.org/downloads/ y marca "Add Python to PATH".
    pause
    exit /b 1
)

python -c "import PIL, numpy" >nul 2>nul
if errorlevel 1 (
    echo [*] Instalando dependencias (Pillow y numpy)...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] No se pudieron instalar las dependencias.
        pause
        exit /b 1
    )
)

echo [*] Abriendo interfaz grafica...
python gui.py
if errorlevel 1 (
    echo.
    echo [!] Ocurrio un error al ejecutar la interfaz.
    pause
)
