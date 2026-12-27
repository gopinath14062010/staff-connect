@echo off
title Staff Connect - Web Hosting
cd /d "%~dp0"
echo Starting Staff Connect web server on http://127.0.0.1:8899 ...
start "Staff Connect Server" /min cmd /c "python server.py"
if exist "D:\Temp\opencode\cloudflared.exe" (
  echo Opening public HTTPS tunnel - watch this window for the trycloudflare.com URL ...
  "D:\Temp\opencode\cloudflared.exe" tunnel --url http://127.0.0.1:8899 --no-autoupdate
) else (
  echo On this laptop, staff can open http://127.0.0.1:8899 or http://192.168.1.33:8899
  echo For a public URL, install cloudflared and run: cloudflared tunnel --url http://127.0.0.1:8899
  pause
)
