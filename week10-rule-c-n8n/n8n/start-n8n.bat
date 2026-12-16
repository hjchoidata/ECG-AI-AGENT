@echo off
rem Week 10: run n8n on this computer only (127.0.0.1), telemetry off, file access limited to the export folder
set N8N_LISTEN_ADDRESS=127.0.0.1
set N8N_DIAGNOSTICS_ENABLED=false
set N8N_RESTRICT_FILE_ACCESS_TO=C:\Users\<you>\ecg-lab\export
n8n start
