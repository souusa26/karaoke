@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

REM ===================================================================
REM  Instalacao do SERVIDOR (desktop com a RTX 3060)
REM
REM  Pode ficar em qualquer lugar: o script descobre a raiz do projeto
REM  a partir da propria localizacao e aceita tanto karaoke-slice quanto
REM  slice como nome das pastas.
REM
REM  Uso:
REM     install-server.bat              usa CUDA 12.6
REM     install-server.bat cu128        usa outra variante
REM
REM  O ultimo passo verifica se o torch pegou mesmo a versao CUDA. Essa
REM  checagem e o motivo principal deste script existir: o pip instala a
REM  versao CPU sem reclamar, e o Demucs passa a levar minutos em vez de
REM  segundos sem nenhum aviso.
REM ===================================================================

set CUDA=%1
if "%CUDA%"=="" set CUDA=cu126

REM -- descobre onde tudo esta -----------------------------------------
set "AQUI=%~dp0"
pushd "%~dp0.."
set "RAIZ=%CD%"
popd

set "SLICE=%RAIZ%\karaoke-slice"
if not exist "%SLICE%" set "SLICE=%RAIZ%\slice"

set "SERVER=%RAIZ%\karaoke-server"
if not exist "%SERVER%" set "SERVER=%RAIZ%\server"

set "VENV=%RAIZ%\.venv-server"

echo ===================================================================
echo  SERVIDOR - instalacao  (variante CUDA: %CUDA%)
echo ===================================================================
echo  raiz do projeto : %RAIZ%
echo  ambiente virtual: %VENV%
if exist "%SLICE%" (echo  pasta slice     : %SLICE%) else (echo  pasta slice     : NAO ENCONTRADA)
if exist "%SERVER%" (echo  pasta server    : %SERVER%) else (echo  pasta server    : NAO ENCONTRADA)
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [!!] Python nao encontrado no PATH.
    echo      Instale do python.org e marque "Add Python to PATH".
    goto :fim
)

echo [1/6] Criando ambiente virtual
if not exist "%VENV%" (
    python -m venv "%VENV%"
    if errorlevel 1 goto :erro
) else (
    echo       ja existe, reaproveitando
)

call "%VENV%\Scripts\activate.bat"
if errorlevel 1 goto :erro

echo.
echo [2/6] Atualizando pip
python -m pip install --upgrade pip --quiet
if errorlevel 1 goto :erro

echo.
echo [3/6] Bibliotecas base
REM sounddevice entra aqui tambem, ainda que o servidor nao precise dele.
REM Enquanto o cliente de verdade nao existe, da para preparar E cantar na
REM mesma maquina sem trocar de ambiente virtual no meio. Custa menos de 1 MB.
python -m pip install --quiet numpy scipy soundfile sounddevice
if errorlevel 1 goto :erro

echo.
echo [4/6] PyTorch com %CUDA%  (download grande, uns 2.5 GB, va tomar um cafe)
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/%CUDA%
if errorlevel 1 (
    echo.
    echo [!!] A instalacao do torch falhou com a variante %CUDA%.
    echo      Veja em https://pytorch.org/get-started/locally/ quais variantes
    echo      existem hoje e rode de novo, por exemplo:
    echo          install-server.bat cu128
    goto :fim
)

echo.
echo [5/6] Demucs e torchcrepe
python -m pip install --quiet demucs torchcrepe
if errorlevel 1 goto :erro

echo.
echo [6/6] Verificando o ambiente
echo.
python "%AQUI%verify.py" --server --client --warm-models
set RESULTADO=%errorlevel%

echo.
if "%RESULTADO%"=="0" (
    echo ===================================================================
    echo  SERVIDOR PRONTO
    echo.
    echo  Toda vez que for usar, ative o ambiente primeiro:
    echo      "%VENV%\Scripts\activate.bat"
    echo.
    echo  Prepare uma musica:
    echo      python "%SLICE%\prepare.py" "E:\Musicas\x.flac" --out "%RAIZ%\preparado"
    echo.
    echo  E cante, nesta mesma maquina e COM FONE DE OUVIDO:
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
