@echo off
cd /d "%~dp0"
start "News Radar" cmd /k "cd /d %~dp0 && if exist local_env.bat call local_env.bat && if not defined NEWS_TRANSLATION_MODE set NEWS_TRANSLATION_MODE=off && python news_alerts_app.py"
start "Content Brief Studio" cmd /k "cd /d %~dp0 && if exist local_env.bat call local_env.bat && python content_brief_studio.py"
