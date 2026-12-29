"""本地 HTTP 代理 → 上游 SOCKS5（RFC 1929 用户名/密码认证）桥。

Chromium（以及 Playwright 的 ``proxy`` 选项）不支持需要认证的 SOCKS5 代理，
启动时会直接抛出::

    BrowserType.launch: Browser does not support socks5 proxy authentication

这里在本机回环地址（127.0.0.1 随机端口）起一个极简 HTTP 代理：
Chromium 用普通的 ``--proxy-server=http://127.0.0.1:<port>`` 连它，
它再把 CONNECT 隧道（HTTPS）与普通 HTTP 代理请求透过带认证的 SOCKS5 上游转发。
只监听 127.0.0.1，其他容器/主机无法访问。
"""

from __future__ import annotations

import ipaddress
import select
import socket
import socketserver
import struct
import threading
from urllib.parse import urlsplit

_RECV_CHUNK = 65536
_HEADER_LIMIT = 65536
_HANDSHAKE_TIMEOUT = 15.0


class Socks5BridgeError(RuntimeError):
    pass


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise Socks5BridgeError("SOCKS5 upstream closed connection during handshake")
        data.extend(chunk)
    return bytes(data)


def _encode_target(host: str) -> bytes:
    """SOCKS5 地址字段：IP 字面量走 IPv4/IPv6，域名走 ATYP=3（由上游解析 DNS）。"""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if isinstance(ip, ipaddress.IPv4Address):
        return b"\x01" + ip.packed
    if isinstance(ip, ipaddress.IPv6Address):
        return b"\x04" + ip.packed
    host_bytes = host.encode("idna")
    if len(host_bytes) > 255:
        raise Socks5BridgeError("target hostname too long for SOCKS5")
    return b"\x03" + bytes([len(host_bytes)]) + host_bytes


def open_socks5_tunnel(
    proxy_host: str,
    proxy_port: int,
    dest_host: str,
    dest_port: int,
    username: str | None = None,
    password: str | None = None,
    timeout: float = _HANDSHAKE_TIMEOUT,
) -> socket.socket:
    """通过 SOCKS5 上游打开到 dest_host:dest_port 的隧道，返回已连接的 socket。"""
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        sock.settimeout(timeout)
        use_auth = username is not None or password is not None
        sock.sendall(b"\x05\x02\x00\x02" if use_auth else b"\x05\x01\x00")
        ver, method = _recv_exact(sock, 2)
        if ver != 0x05:
            raise Socks5BridgeError("invalid SOCKS5 version from upstream")
        if method == 0x02:
            if not use_auth:
                raise Socks5BridgeError("SOCKS5 upstream requires authentication")
            user_bytes = (username or "").encode("utf-8")
            pass_bytes = (password or "").encode("utf-8")
            if len(user_bytes) > 255 or len(pass_bytes) > 255:
                raise Socks5BridgeError("SOCKS5 credentials too long")
            sock.sendall(
                b"\x01"
                + bytes([len(user_bytes)])
                + user_bytes
                + bytes([len(pass_bytes)])
                + pass_bytes
            )
            _, status = _recv_exact(sock, 2)
            if status != 0x00:
                raise Socks5BridgeError("SOCKS5 authentication failed")
        elif method != 0x00:
            raise Socks5BridgeError(f"SOCKS5 method not acceptable: {method}")

        request = b"\x05\x01\x00" + _encode_target(dest_host) + struct.pack(">H", dest_port)
        sock.sendall(request)
        ver, rep, _, atyp = _recv_exact(sock, 4)
        if ver != 0x05 or rep != 0x00:
            raise Socks5BridgeError(f"SOCKS5 CONNECT failed (code {rep})")
        if atyp == 0x01:
            _recv_exact(sock, 4)
        elif atyp == 0x03:
            length = _recv_exact(sock, 1)[0]
            _recv_exact(sock, length)
        elif atyp == 0x04:
            _recv_exact(sock, 16)
        _recv_exact(sock, 2)
        sock.settimeout(None)
        return sock
    except BaseException:
        sock.close()
        raise


def _relay(left: socket.socket, right: socket.socket) -> None:
    peers = {left: right, right: left}
    watched = [left, right]
    while watched:
        try:
            readable, _, _ = select.select(watched, [], [], 120)
        except (OSError, ValueError):
            return
        for sock in readable:
            try:
                data = sock.recv(_RECV_CHUNK)
            except OSError:
                data = b""
            if not data:
                watched.remove(sock)
                try:
                    peers[sock].shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                continue
            try:
                peers[sock].sendall(data)
            except OSError:
                return


def _split_host_port(target: str, default_port: int) -> tuple[str, int]:
    if target.startswith("["):
        host, _, rest = target[1:].partition("]")
        port_text = rest[1:] if rest.startswith(":") else ""
        return host, int(port_text) if port_text.isdigit() else default_port
    if target.count(":") == 1:
        host, _, port_text = target.partition(":")
        if port_text.isdigit():
            return host, int(port_text)
    return target, default_port


class _BridgeHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # noqa: D401
        client: socket.socket = self.request
        client.settimeout(30)
        try:
            head = self._read_request(client)
            if not head:
                return
            first_line = head.partition(b"\r\n")[0].decode("latin-1")
            parts = first_line.split(" ")
            if len(parts) < 3:
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                return
            method, target = parts[0].upper(), parts[1]
            if method == "CONNECT":
                host, port = _split_host_port(target, 443)
            else:
                parsed = urlsplit(target)
                host = parsed.hostname or ""
                port = parsed.port or 80
            if not host:
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n")
                return

            upstream = self.server.upstream  # type: ignore[attr-defined]
            try:
                remote = open_socks5_tunnel(
                    upstream["host"],
                    upstream["port"],
                    host,
                    port,
                    upstream.get("username"),
                    upstream.get("password"),
                )
            except Exception:
                client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
                return
            try:
                if method == "CONNECT":
                    client.sendall(
                        b"HTTP/1.1 200 Connection Established\r\nProxy-Agent: socks5-bridge\r\n\r\n"
                    )
                    remainder = head.partition(b"\r\n\r\n")[2]
                    if remainder:
                        remote.sendall(remainder)
                else:
                    # 普通 HTTP 代理请求：直接透传原始请求（支持 absolute-form 与 keep-alive）。
                    remote.sendall(head)
                _relay(client, remote)
            finally:
                remote.close()
        finally:
            try:
                client.settimeout(None)
            except OSError:
                pass

    @staticmethod
    def _read_request(client: socket.socket) -> bytes:
        buffer = b""
        while b"\r\n\r\n" not in buffer:
            try:
                chunk = client.recv(_RECV_CHUNK)
            except (socket.timeout, OSError):
                return b""
            if not chunk:
                return b""
            buffer += chunk
            if len(buffer) > _HEADER_LIMIT:
                return b""
        return buffer


class _BridgeServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = True


class Socks5Bridge:
    """一次 Chrome 启动使用的本地桥接代理，用完调用 close() 释放监听端口。"""

    def __init__(
        self,
        proxy_host: str,
        proxy_port: int,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        self._server = _BridgeServer(("127.0.0.1", 0), _BridgeHandler)
        self._server.upstream = {  # type: ignore[attr-defined]
            "host": proxy_host,
            "port": proxy_port,
            "username": username,
            "password": password,
        }
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.2},
            name=f"socks5-bridge-{self.port}",
            daemon=True,
        )
        self._closed = False

    @property
    def server_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "Socks5Bridge":
        self._thread.start()
        return self

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._server.shutdown()
        except Exception:
            pass
        try:
            self._server.server_close()
        except Exception:
            pass
        try:
            self._thread.join(timeout=2)
        except Exception:
            pass
