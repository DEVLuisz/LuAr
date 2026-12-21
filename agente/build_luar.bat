@echo off
rem Gera agente\dist\LuAr.exe.
rem Uso:  build_luar.bat            (pausa no final, para quem clica duas vezes)
rem       build_luar.bat --silent   (sem pausa, para automação)
setlocal
cd /d "%~dp0"

python -m pip install -r requirements.txt
if errorlevel 1 goto falhou

python -m PyInstaller --clean -y --onefile --noconsole --name LuAr --noupx --version-file "version_info.txt" --icon "luar_icon.ico" --add-data "luar_icon.ico;." agent_db.py
if errorlevel 1 goto falhou

if not exist "dist\LuAr.exe" goto falhou

echo.
echo Executavel gerado em: %CD%\dist\LuAr.exe
goto fim

:falhou
echo.
echo FALHA no build. Veja as mensagens acima.
set RESULTADO=1

:fim
if not "%~1"=="--silent" pause
exit /b %RESULTADO%
