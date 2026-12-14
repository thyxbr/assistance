@echo off
rem Opens the assistant with voice and screen, without installing the assistente-tela command.
cd /d "%~dp0"
"%LOCALAPPDATA%\Assistente\venv\Scripts\python.exe" -m voice.launcher %*
