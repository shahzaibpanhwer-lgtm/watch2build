"""A small local proxy that lets a downloader reach public addresses only.

Every connection, including each redirect, passes through here. The address that was checked
is the address that is used, so a name cannot switch to a private address after the check.
"""
import base64
import ipaddress
import select
import socket
import socketserver
import threading
import urllib.request
from urllib.parse import unquote, urlsplit

PRIVATE_NAMES = ("localhost", ".localhost", ".local", ".internal", ".lan", ".home.arpa")
NAT64 = ipaddress.ip_network("64:ff9b::/96")


class Blocked(Exception):
    pass


def is_public(text):
    ip = ipaddress.ip_address(text.split("%")[0])
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo or (None, None))[1]
        if ip in NAT64:
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner:
            ip = inner
    return ip.is_global and not ip.is_multicast


def resolve(host, port):
    """Public addresses for a host. Raises Blocked if any answer is not public, OSError if there is none."""
    name = host.lower().rstrip(".")
    if any(name == n or (n[0] == "." and name.endswith(n)) for n in PRIVATE_NAMES):
        raise Blocked(host)
    found = [a[4][0] for a in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not found or not all(is_public(a) for a in found):
        raise Blocked(host)
    return [(a, port) for a in dict.fromkeys(found)]


def upstream(scheme):
    """The proxy this environment already requires, as a parsed URL, or None."""
    value = urllib.request.getproxies().get(scheme)
    return urlsplit(value if "://" in value else "http://" + value) if value else None


def check(host, port, scheme):
    """Raise Blocked for a private target. Returns addresses, or [] when only the upstream proxy can resolve it."""
    try:
        return resolve(host, port)
    except OSError:
        if upstream(scheme):
            return []
        raise


def dial(addresses):
    error = OSError("no address")
    for a in addresses:
        try:
            return socket.create_connection(a, timeout=20)
        except OSError as e:
            error = e
    raise error


def read_head(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        block = sock.recv(8192)
        if not block or len(data) > 65536:
            raise OSError("bad request")
        data += block
    head, _, rest = data.partition(b"\r\n\r\n")
    return head.decode("latin-1").split("\r\n"), rest


def relay(a, b):
    pair = {a: b, b: a}
    while True:
        ready, _, _ = select.select([a, b], [], [], 120)
        if not ready:
            return
        for s in ready:
            block = s.recv(65536)
            if not block:
                return
            pair[s].sendall(block)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        remote = None
        try:
            self.request.settimeout(120)
            lines, rest = read_head(self.request)
            method, target, version = lines[0].split(" ", 2)
            tunnel = method == "CONNECT"
            url = urlsplit("//" + target if tunnel else target)
            scheme = "https" if tunnel else "http"
            if not url.hostname or (not tunnel and url.scheme != "http"):
                raise OSError("bad request")
            port = url.port or (443 if tunnel else 80)
            addresses = check(url.hostname, port, scheme)
            via = upstream(scheme)
            if via:
                remote = socket.create_connection((via.hostname, via.port or 80), timeout=20)
            else:
                remote = dial(addresses)
            remote.settimeout(120)
            headers = [h for h in lines[1:]
                       if h.split(":")[0].lower() not in ("connection", "proxy-connection", "proxy-authorization")]
            if via and via.username:
                login = f"{unquote(via.username)}:{unquote(via.password or '')}".encode()
                headers.append("Proxy-Authorization: Basic " + base64.b64encode(login).decode())
            if tunnel and not via:
                self.request.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                remote.sendall(rest)
            else:
                if not tunnel:
                    headers.append("Connection: close")
                    if not via:
                        target = (url.path or "/") + (f"?{url.query}" if url.query else "")
                head = "\r\n".join([f"{method} {target} {version}", *headers]) + "\r\n\r\n"
                remote.sendall(head.encode("latin-1") + rest)
                if tunnel:      # did the environment's own proxy accept this site?
                    lines, rest = read_head(remote)
                    if lines[0].split(" ")[1:2] != ["200"]:
                        self.server.refused.append(url.hostname)
                    self.request.sendall("\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + rest)
            relay(self.request, remote)
        except Blocked as e:
            self.server.blocked.append(str(e))
            self.fail(403)
        except (OSError, ValueError):
            if remote is None:
                self.fail(502)
        finally:
            if remote:
                remote.close()

    def fail(self, code):
        try:
            self.request.sendall(f"HTTP/1.1 {code} Refused\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        except OSError:
            pass


class Guard(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.blocked = []   # private targets
        self.refused = []   # public sites that this environment does not allow
        self.url = f"http://127.0.0.1:{self.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.shutdown()
        self.server_close()
