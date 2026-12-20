@echo off
cd /d "%~dp0app"
if not exist node_modules call npm install
start "" /min cmd /c "npx electron . > nul 2>&1"
