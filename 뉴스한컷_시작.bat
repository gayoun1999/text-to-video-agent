@echo off
chcp 65001 > nul
title 뉴스한컷 UI (이 창을 닫으면 UI 가 꺼져요)
cd /d "%~dp0"
echo.
echo   뉴스한컷 UI 를 켜는 중이에요...
echo   잠시 뒤 브라우저가 열려요. (안 열리면 주소창에 http://127.0.0.1:8770 )
echo   이 검은 창을 닫으면 UI 가 꺼져요. 작업하는 동안 열어 두세요.
echo.
python 코드\ui\server.py
if errorlevel 1 (
  echo.
  echo   UI 를 켜지 못했어요. 위 메시지를 확인해 주세요.
  pause
)
