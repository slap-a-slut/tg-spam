@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python ne naiden.
  echo Ustanovite Python s https://www.python.org/downloads/windows/
  echo Pri ustanovke vklyuchite opciyu "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [INFO] Sozdayu virtualnoe okruzhenie...
  python -m venv ".venv"
  if errorlevel 1 goto :fail
)

call ".venv\Scripts\activate.bat"
if errorlevel 1 goto :fail

echo [INFO] Ustanavlivayu zavisimosti...
python -m pip install -r "requirements.txt"
if errorlevel 1 goto :fail

echo [INFO] Zapuskayu sender...
python "tg_user_sender.py" --config "config.json"
set EXIT_CODE=%ERRORLEVEL%

if not "%EXIT_CODE%"=="0" (
  echo.
  echo [ERROR] Programma zavershilas s kodom %EXIT_CODE%.
  echo Proverte vyvod vyshe.
  pause
)

exit /b %EXIT_CODE%

:fail
echo.
echo [ERROR] Ne udalos podgotovit okruzhenie ili zapustit skript.
pause
exit /b 1
