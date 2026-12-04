@echo off
rem Teste do SIGp da empresa num Windows: clique duas vezes neste arquivo, dentro da pasta do pacote.
rem Prepara a máquina (WSL 2, Docker Desktop, PowerShell 7), instala e abre o SIGp no navegador (https://sigp.localhost).
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar-sigp.ps1"
echo.
pause
