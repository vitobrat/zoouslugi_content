"""Run a test-only loopback adapter or its independent TLS allowlist gateway.

The worker has no network interface except lo. Only the host gateway resolves
names. It checks SNI before DNS and relays the original TLS stream unchanged.
"""

import argparse
import asyncio
import contextlib
import ipaddress
import os
from pathlib import Path
import re
import socket
import ssl
import struct
import sys


EXACT = frozenset({
    "chatgpt.com", "auth.openai.com",
    "www.instagram.com", "i.instagram.com",
    "html.duckduckgo.com", "search.brave.com", "www.bing.com",
})
MEDIA = re.compile(r"(?:[a-z0-9][a-z0-9-]{0,62}\.){1,3}(?:cdninstagram\.com|fbcdn\.net)")
LOOP = "127.0.0.1"
GATE_DIR = Path("/run/pi-gate")
OFFLINE = b"LOCAL POLICY PASS"


def allowed(name: str) -> bool:
    """Match only ASCII provider, index and media hosts, never URL inputs."""
    return (name.isascii() and len(name) <= 253 and "zoouslugi" not in name
            and (name in EXACT or MEDIA.fullmatch(name) is not None))


def dns_reply(data: bytes) -> bytes:
    """Answer one uncompressed IN question locally. Never forward a packet."""
    ident, flags, questions, answers, authority, _ = struct.unpack_from("!6H", data)
    if flags & 0xF800 or questions != 1 or answers or authority:
        raise ValueError("Invalid DNS question")
    pos = 12
    labels = []
    while size := data[pos]:
        if size > 63 or pos + size > 265:
            raise ValueError("Invalid DNS label")
        label = data[pos + 1:pos + 1 + size].decode("ascii").lower()
        if "." in label:
            raise ValueError("Invalid DNS label")
        labels.append(label)
        pos += size + 1
    qtype, qclass = struct.unpack_from("!HH", data, pos + 1)
    ok = qclass == 1 and allowed(".".join(labels))
    result = b""
    if ok and qtype == 1:
        result = struct.pack("!HHHIH4s", 0xC00C, 1, 1, 5, 4, socket.inet_aton(LOOP))
    return (struct.pack("!6H", ident, 0x8180 if ok else 0x8183, 1, int(bool(result)), 0, 0)
            + data[12:pos + 5] + result)


class Resolver(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        with contextlib.suppress(ValueError, IndexError, struct.error):
            self.transport.sendto(dns_reply(data), addr)


async def hello(reader):
    """Let OpenSSL parse SNI in memory. Emit no handshake bytes or certificates."""
    host = None

    def route(_conn, name, _ctx):
        nonlocal host
        host = name
        return ssl.ALERT_DESCRIPTION_ACCESS_DENIED

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.sni_callback = route
    incoming = ssl.MemoryBIO()
    parser = context.wrap_bio(incoming, ssl.MemoryBIO(), server_side=True)
    prefix = bytearray()
    while len(prefix) < 65536:
        chunk = await reader.read(8192)
        if not chunk:
            break
        prefix.extend(chunk)
        incoming.write(chunk)
        try:
            parser.do_handshake()
        except ssl.SSLWantReadError:
            continue
        except ssl.SSLError:
            if host and allowed(host):
                return host, prefix
        break
    raise ValueError("Not an allowed TLS client")


async def connect(name):
    """Resolve only a validated absolute hostname and pin a public IPv4 address."""
    if not allowed(name):
        raise ValueError("Denied")
    infos = await asyncio.get_running_loop().getaddrinfo(
        name + ".", 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise ValueError("Non-public address")
    return await asyncio.open_connection(str(addresses[0]), 443, family=socket.AF_INET)


async def pipe(reader, writer):
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()


async def relay(client, writer, *, path=None, dry=True):
    """Bridge to the Unix socket, or enforce host policy on its receiving end."""
    peer = None
    tasks = []
    try:
        async with asyncio.timeout(12):
            if path is not None:
                remote, peer = await asyncio.open_unix_connection(path)
            else:
                name, prefix = await hello(client)
                if dry:
                    writer.write(OFFLINE)
                    await writer.drain()
                    print("offline accepted", name, file=sys.stderr, flush=True)
                    return
                remote, peer = await connect(name)
                print("allowed", name, file=sys.stderr, flush=True)
                peer.write(prefix)
                await peer.drain()
        tasks = [asyncio.create_task(pipe(client, peer)), asyncio.create_task(pipe(remote, writer))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (ValueError, OSError, TimeoutError):
        if path is None:
            print("denied or unavailable", file=sys.stderr, flush=True)
    finally:
        for task in tasks:
            task.cancel()
        if peer:
            peer.close()
        writer.close()
        await asyncio.gather(*tasks, return_exceptions=True)


def verify_namespace(dry):
    """Abort if the adapter sees an external interface, privilege or resolver."""
    if {name for _, name in socket.if_nameindex()} != {"lo"} or os.getuid() == 0:
        raise RuntimeError("Require a non-root process in --network none")
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
    if any(int(status[k], 16) for k in ("CapEff", "CapPrm", "CapBnd")) or int(status["NoNewPrivs"]) != 1:
        raise RuntimeError("Require cap-drop ALL and no-new-privileges")
    if Path("/etc/resolv.conf").read_text().strip() != "nameserver 127.0.0.1":
        raise RuntimeError("Unexpected DNS settings")
    path = GATE_DIR / ("dry.sock" if dry else "tls.sock")
    if not path.is_socket() or Path("/var/run/docker.sock").exists():
        raise RuntimeError("Unexpected socket setup")
    if any(v for k, v in os.environ.items() if k.lower() in {
            "http_proxy", "https_proxy", "all_proxy", "socks_proxy", "node_options", "ld_preload"}):
        raise RuntimeError("Unexpected proxy or preloaded environment")
    return str(path)


async def check_node():
    """Verify a child with the same environment policy as the Pi launcher."""
    code = r"""
const fs = require("node:fs");
const status = fs.readFileSync("/proc/self/status", "utf8");
if (Object.keys(require("node:os").networkInterfaces()).join() !== "lo" ||
    fs.readlinkSync("/proc/self/ns/net") !== process.argv[1] ||
    fs.readFileSync("/etc/resolv.conf", "utf8").trim() !== "nameserver 127.0.0.1" ||
    !/^CapEff:\s*0+$/m.test(status) || !/^NoNewPrivs:\s*1$/m.test(status))
  process.exit(1);
console.error("Node: same netns, lo only, caps=0, no-new-privileges");
"""
    proc = await asyncio.create_subprocess_exec(
        "node", "-e", code, os.readlink("/proc/self/ns/net"),
        env={k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ})
    if await proc.wait():
        raise RuntimeError("Node namespace check failed")


def offline_child():
    """Exercise DNS and the Unix bridge from a child with synthetic TLS only."""
    verify_namespace(True)
    if socket.gethostbyname("www.instagram.com") != LOOP:
        raise RuntimeError("Loopback DNS failed")
    try:
        socket.gethostbyname("denied.invalid")
    except socket.gaierror:
        pass
    else:
        raise RuntimeError("Unexpected DNS answer")
    for name in ("denied.invalid", "www.instagram.com"):
        outgoing = ssl.MemoryBIO()
        client = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), outgoing, server_hostname=name)
        with contextlib.suppress(ssl.SSLWantReadError):
            client.do_handshake()
        with socket.create_connection((LOOP, 443), timeout=4) as sock:
            sock.sendall(outgoing.read())
            reply = sock.makefile("rb").read(len(OFFLINE))
        if reply != (OFFLINE if allowed(name) else b""):
            raise RuntimeError("Unexpected offline gateway response")
    print("child: lo only, DNS and TLS policy PASS", file=sys.stderr)


async def run(args):
    if args.mode in ("dry", "gate"):
        path = Path(args.directory) / ("dry.sock" if args.mode == "dry" else "tls.sock")
        if (not path.parent.is_absolute() or path.parent.is_symlink()
                or path.parent.parent.stat().st_uid != os.getuid()
                or path.parent.parent.stat().st_mode & 0o077 or any(path.parent.iterdir())):
            raise RuntimeError("Use a fresh private directory")
        server = await asyncio.start_unix_server(
            lambda r, w: relay(r, w, dry=args.mode == "dry"), path=str(path))
        path.chmod(0o666)  # Its host parent is inside a private 0700 directory.
        print(args.mode, "ready", file=sys.stderr, flush=True)
        async with server:
            await server.serve_forever()
    path = verify_namespace(args.mode == "check")
    await check_node()
    loop = asyncio.get_running_loop()
    dns, _ = await loop.create_datagram_endpoint(Resolver, local_addr=(LOOP, 53))
    try:
        async with await asyncio.start_server(lambda r, w: relay(r, w, path=path), LOOP, 443):
            if args.mode == "check":
                command = [sys.executable, "-I", __file__, "child"]
            else:
                if not args.case:
                    raise ValueError("Missing case")
                command = [sys.executable, "-", args.case]
            process = await asyncio.create_subprocess_exec(*command)
            return await process.wait()
    finally:
        dns.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["dry", "gate", "check", "child", "author"])
    parser.add_argument("case", nargs="?")
    parser.add_argument("--directory")
    options = parser.parse_args()
    if options.mode == "child":
        offline_child()
    else:
        raise SystemExit(asyncio.run(run(options)))
