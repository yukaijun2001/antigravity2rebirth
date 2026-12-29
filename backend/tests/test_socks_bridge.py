from __future__ import annotations

import socket
import struct
import threading

import pytest


class _FakeSocks5Upstream:
    """Minimal SOCKS5 server requiring RFC 1929 auth; echoes tunnel data back."""

    def __init__(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = int(self.sock.getsockname()[1])
        self.targets: list[tuple[str, int]] = []
        self.auth_ok: list[bool] = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @staticmethod
    def _recv_exact(conn: socket.socket, size: int) -> bytes:
        buf = b""
        while len(buf) < size:
            chunk = conn.recv(size - len(buf))
            if not chunk:
                raise EOFError
            buf += chunk
        return buf

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            ver, nmethods = self._recv_exact(conn, 2)
            methods = self._recv_exact(conn, nmethods)
            if ver != 5 or 2 not in methods:
                conn.sendall(b"\x05\xff")
                return
            conn.sendall(b"\x05\x02")
            sub, ulen = self._recv_exact(conn, 2)
            user = self._recv_exact(conn, ulen).decode()
            plen = self._recv_exact(conn, 1)[0]
            password = self._recv_exact(conn, plen).decode()
            ok = user == self.username and password == self.password
            self.auth_ok.append(ok)
            conn.sendall(b"\x01\x00" if ok else b"\x01\x01")
            if not ok:
                return
            ver, cmd, _, atyp = self._recv_exact(conn, 4)
            if atyp == 3:
                length = self._recv_exact(conn, 1)[0]
                host = self._recv_exact(conn, length).decode()
            elif atyp == 1:
                host = socket.inet_ntoa(self._recv_exact(conn, 4))
            else:
                self._recv_exact(conn, 16)
                host = "v6"
            port = struct.unpack(">H", self._recv_exact(conn, 2))[0]
            self.targets.append((host, port))
            conn.sendall(b"\x05\x00\x00\x01" + socket.inet_aton("127.0.0.1") + struct.pack(">H", 0))
            while True:
                data = conn.recv(4096)
                if not data:
                    return
                conn.sendall(data)
        except Exception:
            pass
        finally:
            conn.close()

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def test_bridge_tunnels_connect_through_authenticated_socks5():
    from app.services.socks5_bridge import Socks5Bridge

    upstream = _FakeSocks5Upstream("sock-user", "sock-pass")
    bridge = Socks5Bridge("127.0.0.1", upstream.port, "sock-user", "sock-pass").start()
    try:
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
        sock.sendall(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
        resp = sock.recv(1024)
        assert b"200 Connection Established" in resp
        sock.sendall(b"ping-through-tunnel")
        assert sock.recv(1024) == b"ping-through-tunnel"
        sock.close()
    finally:
        bridge.close()
        upstream.close()

    assert upstream.targets == [("example.com", 443)]
    assert upstream.auth_ok == [True]


def test_bridge_reports_bad_gateway_when_upstream_auth_fails():
    from app.services.socks5_bridge import Socks5Bridge

    upstream = _FakeSocks5Upstream("sock-user", "correct-sock-pass")
    bridge = Socks5Bridge("127.0.0.1", upstream.port, "sock-user", "wrong-sock-pass").start()
    try:
        sock = socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
        sock.sendall(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
        assert b"502 Bad Gateway" in sock.recv(1024)
        sock.close()
    finally:
        bridge.close()
        upstream.close()
    assert upstream.auth_ok == [False]


def test_playwright_proxy_session_uses_local_bridge_for_authenticated_socks5():
    from app.services import headed_browser

    cfg, bridge = headed_browser._playwright_proxy_session(
        "socks5://sock-user:sock-pass@10.0.0.5:1080"
    )
    try:
        assert bridge is not None
        assert cfg == {"server": f"http://127.0.0.1:{bridge.port}"}
    finally:
        bridge.close()


def test_playwright_proxy_session_keeps_http_and_authless_socks5_direct():
    from app.services import headed_browser

    cfg, bridge = headed_browser._playwright_proxy_session("http://user:pass@10.0.0.5:8080")
    assert bridge is None
    assert cfg == {"server": "http://10.0.0.5:8080", "username": "user", "password": "pass"}

    cfg, bridge = headed_browser._playwright_proxy_session("socks5://10.0.0.5:1080")
    assert bridge is None
    assert cfg == {"server": "socks5://10.0.0.5:1080"}

    assert headed_browser._playwright_proxy_session(None) == (None, None)
