@echo off
setlocal
chcp 65001 >nul

REM ===================================================================
REM  Instalacao do CLIENTE (notebook que vai tocar e capturar)
REM
REM  Leve de proposito. O cliente NAO precisa de torch, nem de Demucs,
REM  nem de CREPE. Toda a carga pesada roda no servidor, na ingestao.
REM  Aqui so entra DSP em numpy, que e o que o YIN precisa.
REM
REM  Pode ficar em qualquer lugar: descobre a raiz do projeto sozinho.
REM ===================================================================

set "AQUI=%~dp0"
pushd "%~dp0.."
set "RAIZ=%CD%"
popd

set "SLICE=%RAIZ%\karaoke-slice"
if not exist "%SLICE%" set "SLICE=%RAIZ%\slice"

set "VENV=%RAIZ%\.venv-client"

echo ===================================================================
echo  CLIENTE - instalacao
echo ===================================================================
echo  raiz do projeto : %RAIZ%
echo  ambiente virtual: %VENV%
if exist "%SLICE%" (echo  pasta slice     : %SLICE%) else (echo  pasta slice     : NAO ENCONTRADA)
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [!!] Python nao encontrado no PATH.
    echo      Instale do python.org e marque "Add Python to PATH".
    goto :fim
)

echo [1/4] Criando ambiente virtual
if not exist "%VENV%" (
    python -m venv "%VENV%"
    if errorlevel 1 goto :erro
) else (
    echo       ja existe, reaproveitando
)

call "%VENV%\Scripts\activate.bat"
if errorlevel 1 goto :erro

echo.
echo [2/4] Atualizando pip
python -m pip install --upgrade pip --quiet
if errorlevel 1 goto :erro

echo.
echo [3/4] Dependencias  (rapido, nenhuma e pesada)
python -m pip install --quiet numpy scipy sounddevice soundfile
if errorlevel 1 goto :erro

echo.
echo [4/4] Verificando o ambiente
echo.
python "%AQUI%verify.py" --client
set RESULTADO=%errorlevel%

echo.
if "%RESULTADO%"=="0" (
    echo ===================================================================
    echo  CLIENTE PRONTO
    echo.
    echo  Toda vez que for usar, ative o ambiente primeiro:
    echo      "%VENV%\Scripts\activate.bat"
    echo.
    echo  Confira que o algoritmo esta ok:
    echo      python "%SLICE%\test_slice.py"
    echo.
    echo  Veja os dispositivos de audio:
    echo      python "%SLICE%\sing.py" --list-devices
    echo.
    echo  E cante, COM FONE DE OUVIDO:
    echo      python "%SLICE%\sing.py" "%RAIZ%\preparado"
    echo ===================================================================
) else (
    echo ===================================================================
    echo  Instalou, mas a verificacao apontou problemas. Leia acima.
    echo ===================================================================
)
goto :fim

:erro
echo.
echo [!!] Um passo falhou. A mensagem de erro esta acima.

:fim
echo.
pause
endlocal
