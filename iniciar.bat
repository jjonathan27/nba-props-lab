@echo off
REM Windows: doble clic para arrancar (o: iniciar.bat verify)
cd /d "%~dp0"
where py >nul 2>nul && (py -3 start.py %*) || (python start.py %*)
pause
