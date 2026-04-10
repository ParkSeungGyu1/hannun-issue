@echo off
cd /d "%~dp0"
if exist "local_env.bat" call "local_env.bat"
python content_brief_studio.py
