@echo off
rem Prepara o cache da tela Analise (dias completos ainda no banco). Nao apaga nada.
rem Chamado pela tarefa agendada "LuAr_ResumoPainel" (todo dia 02:30). Log: C:\LuAr_2.0\arquivo\arquivamento.log
pushd "%~dp0.."
".venv\Scripts\python.exe" -m database.arquivar_dados --resumir %*
set RESULTADO=%ERRORLEVEL%
popd
exit /b %RESULTADO%
