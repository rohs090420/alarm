"""단일 인스턴스 보장.

* QLockFile 로 한 번에 하나의 프로세스만 "주 인스턴스"가 되게 한다
  (프로세스가 비정상 종료되어 남은 잠금 파일은 Qt 가 PID 로 확인해 정리).
* 주 인스턴스는 QLocalServer 를 열어 둔다. 두 번째로 실행된 프로세스는 서버에 "show" 를
  보내고, 주 인스턴스가 "ok" 로 답하면(또는 잠시 기다려도 답이 없으면) 종료한다.
  주 인스턴스는 그 신호를 받아 창을 앞으로 띄운다.
"""

from __future__ import annotations

import getpass
import hashlib
import logging
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .. import APP_NAME
from . import winapi

log = logging.getLogger(__name__)

MESSAGE_SHOW = b"show"
MESSAGE_ACK = b"ok"
ACK_TIMEOUT_MS = 1500


def server_name(data_dir: Path) -> str:
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    digest = hashlib.sha1(f"{user}|{Path(data_dir).resolve()}".encode()).hexdigest()[:12]
    return f"{APP_NAME}-{digest}"


class SingleInstance(QObject):
    activated = Signal()  # 다른 실행 시도에서 "창 보여줘" 요청이 옴

    def __init__(self, data_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.name = server_name(data_dir)
        self._lock = QLockFile(str(Path(data_dir) / "alarmapp.lock"))
        self._lock.setStaleLockTime(0)  # 시간 기준이 아니라 PID 로 비정상 종료 판단
        self._server: QLocalServer | None = None

    def acquire(self) -> bool:
        """주 인스턴스가 되면 True. 이미 실행 중이면 기존 인스턴스를 깨우고 False."""
        if not self._lock.tryLock(200):
            self.notify_existing()
            return False
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not self._server.listen(self.name):
            QLocalServer.removeServer(self.name)  # 남은 소켓 파일 정리 (Unix)
            if not self._server.listen(self.name):
                log.warning("단일 인스턴스 서버를 열지 못했습니다: %s", self._server.errorString())
        self._server.newConnection.connect(self._on_connection)
        return True

    def notify_existing(self) -> bool:
        winapi.allow_set_foreground_any()
        socket = QLocalSocket()
        socket.connectToServer(self.name)
        if not socket.waitForConnected(1000):
            log.warning("기존 인스턴스에 연결하지 못했습니다: %s", socket.errorString())
            return False
        socket.write(MESSAGE_SHOW)
        socket.flush()
        socket.waitForBytesWritten(1000)
        # 기존 인스턴스가 받았다고 답할 때까지 잠깐 기다린다. 바로 끊으면 Windows 명명 파이프에서
        # 메시지를 읽기 전에 연결이 닫힐 수 있고, 이 프로세스가 살아 있는 동안이어야
        # AllowSetForegroundWindow 로 넘겨준 "창을 앞으로" 권한도 확실히 쓸 수 있다.
        acked = socket.waitForReadyRead(ACK_TIMEOUT_MS) and MESSAGE_ACK in bytes(socket.readAll())
        if not acked:
            log.info("기존 인스턴스의 응답이 없습니다 (요청은 보냄)")
        socket.disconnectFromServer()
        if socket.state() != QLocalSocket.LocalSocketState.UnconnectedState:
            socket.waitForDisconnected(500)
        return True

    def _on_connection(self) -> None:
        assert self._server is not None
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            conn.readyRead.connect(lambda c=conn: self._read(c))
            conn.disconnected.connect(conn.deleteLater)
            if conn.bytesAvailable():
                self._read(conn)

    def _read(self, conn: QLocalSocket) -> None:
        data = bytes(conn.readAll())
        if MESSAGE_SHOW in data:
            conn.write(MESSAGE_ACK)
            conn.flush()
            self.activated.emit()

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None
        if self._lock.isLocked():
            self._lock.unlock()
