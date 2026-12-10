@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt
if errorlevel 1 goto failed
python run.py
if errorlevel 1 goto failed
goto end
:failed
echo.
echo LoopGoals could not start. Check the error above.
pause
:end
