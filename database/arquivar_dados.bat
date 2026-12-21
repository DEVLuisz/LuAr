@echo off
rem Arquivamento semanal do LuAr: salva em C:\LuAr_2.0\arquivo e apaga do banco o que tem mais de 7 dias.
rem Chamado pela tarefa agendada "LuAr_Arquivamento" (domingo 03:00). Log: C:\LuAr_2.0\arquivo\arquivamento.log
pushd "%~dp0.."
".venv\Scripts\python.exe" -m database.arquivar_dados --apply %*
set RESULTADO=%ERRORLEVEL%
popd
exit /b %RESULTADO%
