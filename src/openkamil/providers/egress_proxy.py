"""Proxy wyjścia z listą dozwolonych domen (tylko CONNECT). Jedyna droga „mózgu” do internetu: api.anthropic.com itp.

Blokuje też adresy prywatne, pętlę zwrotną, link-local i metadane chmury (ochrona przed SSRF), chyba że wpisano je
wprost w `allow_private`. Decyzje są logowane (bez treści ruchu).
"""

from __future__ import annotations

import ipaddress
import socket
import socketserver
import threading
from collections.abc import Iterable


def is_forbidden_ip(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved or a.is_unspecified


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        srv: EgressProxy = self.server.owner  # type: ignore[attr-defined]
        try:
            first = self.rfile.readline(4096).decode("latin1").strip()
            while True:  # zjadamy nagłówki
                line = self.rfile.readline(4096)
                if line in (b"\r\n", b"\n", b""):
                    break
            parts = first.split()
            if len(parts) < 2 or parts[0].upper() != "CONNECT":
                return self._reply(405, "tylko CONNECT")
            host, _, port = parts[1].rpartition(":")
            host = host.strip("[]").lower()
            if not srv.host_allowed(host):
                srv.log.append((host, "deny-domain"))
                return self._reply(403, "domena spoza listy")
            try:
                infos = socket.getaddrinfo(host, int(port), type=socket.SOCK_STREAM)
            except (socket.gaierror, ValueError):
                return self._reply(502, "nie można rozwiązać")
            ips = [i[4][0] for i in infos]
            if host not in srv.allow_private and any(is_forbidden_ip(ip) for ip in ips):
                srv.log.append(
                    (host, "deny-private-ip")
                )  # jeśli CHOCIAŻ JEDEN adres jest prywatny: odmowa (DNS rebinding)
                return self._reply(403, "adres prywatny")
            upstream = None
            for ip in ips:
                try:
                    upstream = socket.create_connection((ip, int(port)), timeout=10)
                    break
                except OSError:
                    continue
            if upstream is None:
                return self._reply(502, "brak połączenia")
            srv.log.append((host, "allow"))
            self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            self.wfile.flush()
            self._pipe(upstream)
        except OSError:
            pass

    def _reply(self, code: int, msg: str):
        self.wfile.write(f"HTTP/1.1 {code} {msg}\r\nContent-Length: 0\r\n\r\n".encode())

    def _pipe(self, upstream: socket.socket):
        def pump(src, dst):
            try:
                while True:
                    d = src.recv(65536)
                    if not d:
                        break
                    dst.sendall(d)
            except OSError:
                pass
            finally:
                try:
                    dst.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        t = threading.Thread(target=pump, args=(upstream, self.connection), daemon=True)
        t.start()
        pump(self.connection, upstream)
        t.join(2)
        upstream.close()


class EgressProxy:
    def __init__(self, allowed_domains: Iterable[str], allow_private: Iterable[str] = (), port: int = 0):
        self.allowed = [d.lower() for d in allowed_domains]
        self.allow_private = {d.lower() for d in allow_private}
        self.log: list[tuple[str, str]] = []
        self._srv = socketserver.ThreadingTCPServer(("127.0.0.1", port), _Handler)
        self._srv.daemon_threads = True
        self._srv.owner = self  # type: ignore[attr-defined]
        self.port = self._srv.server_address[1]
        self._t = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def host_allowed(self, host: str) -> bool:
        return any(host == d or host.endswith("." + d) for d in self.allowed)

    def start(self) -> EgressProxy:
        self._t.start()
        return self

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()
