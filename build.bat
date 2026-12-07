@echo off
rem ==========================================================================
rem  AlarmApp 빌드 스크립트 (Windows)
rem    build.bat               테스트 → 단일 exe 빌드 → exe 자체 점검
rem    build.bat --skip-tests  단위 테스트 생략
rem  결과: dist\AlarmApp.exe, dist\selftest_report.json
rem ==========================================================================
setlocal EnableExtensions
chcp 65001 > nul
cd /d "%~dp0"

set "APP_NAME=AlarmApp"
set "VENV=.venv"

rem ---- 1) Python 3.11 이상 찾기 (3.11 ~ 3.15 지원) ----
set "PY="
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" > nul 2> nul && set "PY=python"
if not defined PY (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" > nul 2> nul && set "PY=py -3"
)
if not defined PY (
    echo [오류] Python 3.11 이상이 필요합니다. https://www.python.org/downloads/ 에서 설치하세요.
    goto :fail
)
echo 사용할 Python:
%PY% -c "import sys, platform; print('   ', sys.version.split()[0], platform.architecture()[0], sys.executable)"

rem ---- 2) 가상환경 + 패키지 ----
if not exist "%VENV%\Scripts\python.exe" (
    echo [1/5] 가상환경 만드는 중: %VENV%
    %PY% -m venv "%VENV%" || goto :fail
)
set "PYTHON=%VENV%\Scripts\python.exe"
echo [2/5] 패키지 설치 중...
"%PYTHON%" -m pip install --upgrade pip > nul
rem  예전 버전에서 설치된 원래 pygame 이 남아 있으면 pygame-ce 와 파일이 겹치므로 먼저 지운다.
"%PYTHON%" -m pip show pygame > nul 2> nul && "%PYTHON%" -m pip uninstall -y pygame pygame-ce
rem  pygame-ce 와 PySide6 는 미리 만들어진 설치 파일(wheel)만 쓴다.
rem  (없을 때 소스 컴파일을 시도하면 Visual Studio 가 필요하고 알아보기 힘든 오류가 난다)
"%PYTHON%" -m pip install --only-binary=pygame-ce,PySide6 -r requirements.txt -r requirements-dev.txt || goto :pipfail

rem ---- 3) 단위 테스트 ----
if /i "%~1"=="--skip-tests" (
    echo [3/5] 단위 테스트 생략
) else (
    echo [3/5] 단위 테스트 실행 중...
    set "QT_QPA_PLATFORM=offscreen"
    set "SDL_AUDIODRIVER=dummy"
    "%PYTHON%" -m pytest -q || goto :fail
    set "QT_QPA_PLATFORM="
    set "SDL_AUDIODRIVER="
)

rem ---- 4) PyInstaller 단일 exe ----
rem  --collect-all holidays : holidays 는 국가 모듈을 동적으로 불러오므로 통째로 포함해야
rem                           exe 에서도 한국 공휴일(설날, 추석, 대체공휴일)이 계산된다.
rem  --add-data assets      : 아이콘, 기본 알람음(mp3), 비프음(wav) -> 실행 시 sys._MEIPASS\assets
echo [4/5] PyInstaller 로 exe 만드는 중...
"%PYTHON%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name "%APP_NAME%" ^
    --icon "assets\icon.ico" ^
    --add-data "assets;assets" ^
    --paths src ^
    --collect-all holidays ^
    --exclude-module tkinter ^
    src\main.py || goto :fail

rem ---- 5) 빌드된 exe 자체 점검 ----
rem  리소스(_MEIPASS), 2026년 추석 연휴 공휴일 인식, mp3 재생, ICS, 저장소를 확인한다.
echo [5/5] exe 자체 점검 중...
if exist "dist\selftest_report.json" del "dist\selftest_report.json"
start "" /wait "dist\%APP_NAME%.exe" --selftest "dist\selftest_report.json"
set "SELFTEST_RC=%errorlevel%"
if exist "dist\selftest_report.json" type "dist\selftest_report.json"
echo.
if not "%SELFTEST_RC%"=="0" (
    echo [오류] 자체 점검 실패 (코드 %SELFTEST_RC%^). 위 보고서를 확인하세요.
    goto :fail
)

echo.
echo 완료: dist\%APP_NAME%.exe
goto :done

:pipfail
echo.
echo [오류] 패키지 설치에 실패했습니다.
echo   - 지원하는 Python: 3.11 ~ 3.15 (64비트). 위에 표시된 "사용할 Python" 버전을 확인하세요.
echo   - 인터넷 연결(회사망 프록시 등)을 확인하세요.
echo   - 그래도 안 되면 .venv 폴더를 지우고 build.bat 를 다시 실행하세요.
goto :fail

:fail
echo.
echo 빌드에 실패했습니다.
if not defined CI pause
exit /b 1

:done
if not defined CI pause
exit /b 0
