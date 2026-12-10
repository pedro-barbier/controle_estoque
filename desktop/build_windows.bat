@echo off
setlocal
rem Roda a partir da raiz do repositório, que contém os pacotes desktop/ e nucleo/.
cd /d "%~dp0.."

echo ============================================
echo  Gerando o executavel do Controle de Estoque
echo ============================================
echo.

echo Instalando as dependencias (se necessario)...
python -m pip install --upgrade -r desktop\requirements.txt -r desktop\requirements-build.txt
if errorlevel 1 (
    echo.
    echo ERRO: nao foi possivel instalar as dependencias.
    echo Verifique se o Python esta instalado e disponivel no PATH.
    pause
    exit /b 1
)

echo.
echo Gerando o executavel (isso pode levar um minuto)...
python -m PyInstaller --onefile --windowed --name ControleEstoqueCafe --clean --paths . ^
    --icon desktop\icon.png --add-data "desktop\icon.png;." --hidden-import pystray._win32 ^
    desktop\__main__.py
if errorlevel 1 (
    echo.
    echo ERRO: falha ao gerar o executavel. Veja a mensagem acima.
    echo Se o erro mencionar um arquivo .dll faltando de tcl/tk
    echo ^(ex: tcl90.dll, tk90.dll^), veja o arquivo docs\DEPLOY-desktop.md
    echo na secao "Solucao de problemas".
    pause
    exit /b 1
)

echo.
echo ============================================
echo  Pronto!
echo  Executavel gerado em: dist\ControleEstoqueCafe.exe (na raiz do projeto)
echo ============================================
echo.
echo Copie esse arquivo (sozinho, sem mais nada) para onde quiser
echo usar o programa, por exemplo a Area de Trabalho.
echo.
echo Na primeira vez que for aberto, ele cria uma pasta "data" do
echo lado do executavel com os arquivos de produtos, entradas e
echo saidas. Essa pasta "data" deve sempre ficar junto do .exe.
echo.
pause
