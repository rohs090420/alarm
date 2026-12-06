"""AlarmApp 진입점.

소스 실행:   python src/main.py
exe 빌드:   build.bat  (PyInstaller --onefile --windowed)
자체 점검:   AlarmApp.exe --selftest report.json
"""

import sys

from alarmapp.app import run

if __name__ == "__main__":
    sys.exit(run())
