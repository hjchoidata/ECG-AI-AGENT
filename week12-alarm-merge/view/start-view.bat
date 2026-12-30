@echo off
rem Local ECG review screen. 127.0.0.1 only, telemetry off (.streamlit/config.toml)
call conda activate ecg-view
cd /d "%~dp0"
streamlit run app.py
pause
