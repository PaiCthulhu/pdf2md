@echo off
setlocal
rem Conversor PDF -> Markdown com Docling (pdf2md.py e pacote conversor), rodando no .venv\ do repositorio.
rem A configuracao desta maquina vem do .env (modelo: .env.exemplo): pastas, modelos, figuras, links.
set "CASA=%~dp0"
rem O .env e lido em UTF-8 (o padrao do Bloco de Notas); depois a pagina de codigo do console volta
for /f "tokens=2 delims=:." %%C in ('chcp') do set "PAGINA=%%C"
chcp 65001 >nul
if exist "%CASA%.env" for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%CASA%.env") do set "%%A=%%B"
chcp %PAGINA% >nul
rem Sem PYTHONUTF8, os emojis do script quebram em cp1252 quando a saida e redirecionada
set "PYTHONUTF8=1"
if not defined PDF2MD_PYTHON set "PDF2MD_PYTHON=%CASA%.venv\Scripts\python.exe"
if not defined PDF2MD_ENTRADA set "PDF2MD_ENTRADA=entrada"
if not defined PDF2MD_SAIDA set "PDF2MD_SAIDA=saida"
rem Caminho relativo no .env vale a partir da pasta do repositorio
pushd "%CASA%"
for %%I in ("%PDF2MD_ENTRADA%") do set "PDF2MD_ENTRADA=%%~fI"
for %%I in ("%PDF2MD_SAIDA%") do set "PDF2MD_SAIDA=%%~fI"
for %%I in ("%PDF2MD_PYTHON%") do set "PDF2MD_PYTHON=%%~fI"
if defined HF_HOME for %%I in ("%HF_HOME%") do set "HF_HOME=%%~fI"
if defined EASYOCR_MODULE_PATH for %%I in ("%EASYOCR_MODULE_PATH%") do set "EASYOCR_MODULE_PATH=%%~fI"
popd
set "SCRIPT=%CASA%pdf2md.py"

if exist "%PDF2MD_PYTHON%" goto :python_ok
echo Python nao encontrado: "%PDF2MD_PYTHON%"
echo Rode "uv sync" na pasta do repositorio, ou defina PDF2MD_PYTHON no .env.
if "%~1"=="" pause
exit /b 1

:python_ok
if not "%~1"=="" goto :com_argumentos

rem Sem argumentos (duplo clique): escolhe entre os PDFs da pasta de entrada e grava na de saida
if not exist "%PDF2MD_ENTRADA%" mkdir "%PDF2MD_ENTRADA%"
pushd "%PDF2MD_ENTRADA%" || goto :sem_entrada
rem O "\." evita que uma barra no fim do caminho escape as aspas na linha de comando do Python
"%PDF2MD_PYTHON%" "%SCRIPT%" -o "%PDF2MD_SAIDA%\."
popd
pause
exit /b

:sem_entrada
echo Pasta de entrada inacessivel: "%PDF2MD_ENTRADA%"
echo Confira PDF2MD_ENTRADA no .env.
pause
exit /b 1

:com_argumentos
"%PDF2MD_PYTHON%" "%SCRIPT%" %*
exit /b %ERRORLEVEL%
