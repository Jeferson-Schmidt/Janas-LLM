@echo off
"%SystemRoot%\System32\chcp.com" 65001 >nul
for %%I in ("%~dp0..\models") do set "JANAS_MODELS=%%~fI"
rem GPU por padrao desde 03/12/2026 (Janas v2026.11.28 roda o modelo na RTX 5070).
rem Para so a CPU, descomente a linha abaixo.
rem set "JANAS_GPU=0"
for %%I in ("%~dp0..\bin\janas\janas-chat.exe") do set "JANAS_CHAT=%%~fI"
"%JANAS_CHAT%" qwen3.6-35b-a3b --reserve 8 --no-tune
