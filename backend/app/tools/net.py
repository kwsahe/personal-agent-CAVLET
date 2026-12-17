"""브라우저의 모든 통신이 지나는 로컬 관문.

관문이 직접 이름을 풀고 공인 IP 인지 확인한 뒤 '그 IP' 로 연결한다. 그래서 리다이렉트나
DNS 바꿔치기로 사설망·이 PC·클라우드 메타데이터 주소에 닿을 수 없다.
"""

import asyncio
import contextlib
import ipaddress
import socket
from urllib.parse import urlsplit

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_6TO4 = ipaddress.ip_network("2002::/16")
MAX_HEADER = 64 * 1024


def is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        elif addr in _NAT64 or addr in _6TO4 or addr.teredo:
            return False
    return addr.is_global and not addr.is_multicast


class Blocked(Exception):
    pass


async def vet(host: str, port: int, allow: set[str]) -> str:
    """연결해도 되는 IP 하나를 돌려준다."""
    host = host.strip("[]").rstrip(".").lower()
    if f"{host}:{port}" in allow:
        return host
    if port not in (80, 443):
        raise Blocked(f"허용되지 않은 포트입니다: {port}")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise Blocked("주소를 찾을 수 없습니다. 인터넷 연결과 주소를 확인해 주세요.") from e
    ips = [str(i[4][0]) for i in infos]
    if not ips or not all(is_public(ip) for ip in ips):
        raise Blocked("내부 네트워크 주소에는 접속하지 않습니다.")
    return ips[0]


class EgressProxy:
    def __init__(self, allow: set[str] | None = None) -> None:
        self.allow = allow or set()
        self.blocked: list[str] = []
        self._server: asyncio.Server | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self.url = ""

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", 0, limit=MAX_HEADER)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _accept(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self._tasks.add(task)
        try:
            await self._handle(r, w)
        except (OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            self._tasks.discard(task)
            w.close()

    async def _handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        head = (await asyncio.wait_for(r.readuntil(b"\r\n\r\n"), 30)).decode("latin-1")
        lines = head.split("\r\n")
        method, target, _ = lines[0].split(" ", 2)
        tunnel = method == "CONNECT"
        url = urlsplit(f"//{target}" if tunnel else target)
        host, port = url.hostname or "", url.port or (443 if tunnel else 80)
        try:
            if not tunnel and url.scheme != "http":
                raise Blocked("지원하지 않는 주소 형식입니다.")
            ip = await vet(host, port, self.allow)
        except Blocked as e:
            self.blocked.append(f"{host}:{port} {e}")
            w.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await w.drain()
            return
        try:
            ur, uw = await asyncio.wait_for(asyncio.open_connection(ip, port), 15)
        except (OSError, TimeoutError):
            w.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await w.drain()
            return
        try:
            if tunnel:
                w.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await w.drain()
            else:
                path = (url.path or "/") + (f"?{url.query}" if url.query else "")
                drop = ("proxy-", "connection:", "keep-alive:")
                kept = [ln for ln in lines[1:] if ln and not ln.lower().startswith(drop)]
                # 연결 하나로 요청 하나만 보내 다른 사이트의 요청이 섞이지 않게 한다.
                uw.write(
                    "\r\n".join([f"{method} {path} HTTP/1.1", *kept, "Connection: close", "", ""]).encode("latin-1")
                )
                await uw.drain()
            await self._relay(r, uw, ur, w)
        finally:
            uw.close()

    @staticmethod
    async def _relay(
        r: asyncio.StreamReader, uw: asyncio.StreamWriter, ur: asyncio.StreamReader, w: asyncio.StreamWriter
    ) -> None:
        async def pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
            while data := await src.read(65536):
                dst.write(data)
                await dst.drain()
            with contextlib.suppress(OSError):
                dst.write_eof()

        up, down = asyncio.create_task(pump(r, uw)), asyncio.create_task(pump(ur, w))
        try:
            await down  # 서버가 응답을 끝내면 이 연결은 끝이다
        finally:
            up.cancel()
            down.cancel()
            await asyncio.gather(up, down, return_exceptions=True)
