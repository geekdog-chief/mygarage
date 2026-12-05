@echo off
start "" "http://127.0.0.1:8790"
cd /d %~dp0backend
python run.py
