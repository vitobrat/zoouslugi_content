"""Verify the closed gateway using only memory, Unix sockets and loopback."""

import asyncio
import socket
import ssl
import struct
from unittest.mock import patch
from types import SimpleNamespace

import pytest

from scripts import qa_egress as gate


def synthetic(name):
    """Produce a normal client handshake in memory without sending it."""
    data = ssl.MemoryBIO()
    obj = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), data, server_hostname=name)
    with pytest.raises(ssl.SSLWantReadError):
        obj.do_handshake()
    return data.read()


@pytest.mark.parametrize("name", [
    "zoouslugi.com", "my.zoouslugi.com", "a.b.zoouslugi.com",
    "r.jina.ai", "www.instagram.com.unlisted.invalid", "127.0.0.1", "www.bing.com",
    "chatgpt.com.", "cdninstagram.com", "zoouslugi.com.fbcdn.net",
])
def test_policy_is_closed_before_resolution(name):
    assert not gate.allowed(name)
    with patch.object(socket, "getaddrinfo", side_effect=AssertionError):
        with pytest.raises(ValueError):
            asyncio.run(gate.connect(name))


def test_local_dns_answers_only_approved_ipv4():
    def reply(name, kind):
        labels = b"".join(bytes([len(label)]) + label.encode() for label in name.split("."))
        request = struct.pack("!6H", 17, 256, 1, 0, 0, 0) + labels + struct.pack("!BHH", 0, kind, 1)
        return gate.dns_reply(request)

    for host in ("i.instagram.com", "scontent.cdninstagram.com", "video.xx.fbcdn.net", "chatgpt.com"):
        assert reply(host, 1).endswith(socket.inet_aton("127.0.0.1"))
        assert reply(host, 28)[6:8] == b"\x00\x00"
    assert reply("denied.invalid", 1)[3] & 15 == 3
    with pytest.raises(ValueError):
        gate.dns_reply(struct.pack("!6H", 17, 256, 1, 0, 0, 0) + b"\xc0\x0c")


@pytest.mark.parametrize("mode, filename", [("dry", "dry.sock"), ("gate", "tls.sock")])
def test_offline_and_forwarding_sockets_are_separate(tmp_path, mode, filename):
    async def run():
        directory = tmp_path / "share"
        directory.mkdir(mode=0o711)
        tmp_path.chmod(0o700)
        ready = asyncio.Event()
        start = asyncio.start_unix_server

        async def watch(*args, **kwargs):
            server = await start(*args, **kwargs)
            ready.set()
            return server

        args = SimpleNamespace(mode=mode, directory=str(directory))
        with patch.object(asyncio, "start_unix_server", watch):
            task = asyncio.create_task(gate.run(args))
            try:
                await asyncio.wait_for(ready.wait(), 2)
                assert list(directory.iterdir()) == [directory / filename]
                assert (directory / filename).is_socket()
                with pytest.raises(RuntimeError):
                    await gate.run(args)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


def test_allowlist_checked_on_unix_side_without_client_cooperation(tmp_path):
    async def run():
        path = str(tmp_path / "test.sock")
        allowed = synthetic("chatgpt.com")
        denied = synthetic("denied.invalid")
        server = await asyncio.start_unix_server(gate.relay, path)
        async with server:
            for prefix in (denied, b"GET / HTTP/1.1\r\n\r\n", allowed):
                reader, writer = await asyncio.open_unix_connection(path)
                writer.write(prefix[:4])
                await writer.drain()
                await asyncio.sleep(0)
                writer.write(prefix[4:])
                await writer.drain()
                answer = await asyncio.wait_for(reader.read(), 2)
                assert answer == (gate.OFFLINE if prefix == allowed else b"")
                writer.close()

    with patch.object(socket, "getaddrinfo", side_effect=AssertionError), patch.object(
            gate, "connect", side_effect=AssertionError):
        asyncio.run(run())


def test_duplex_loopback_preserves_original_tls_bytes(tmp_path):
    async def run():
        hello = synthetic("www.instagram.com")
        payload = hello + b"test bytes"
        path = str(tmp_path / "stream.sock")
        names = []

        async def receive(reader, writer):
            data = await reader.readexactly(len(payload))
            writer.write(data)
            await writer.drain()
            writer.close()

        async def local(name):
            names.append(name)
            return await asyncio.open_connection(gate.LOOP, port)

        upstream = await asyncio.start_server(receive, gate.LOOP, 0)
        port = upstream.sockets[0].getsockname()[1]
        host = await asyncio.start_unix_server(lambda r, w: gate.relay(r, w, dry=False), path)
        adapter = await asyncio.start_server(lambda r, w: gate.relay(r, w, path=path), gate.LOOP, 0)
        async with upstream, host, adapter:
            with patch.object(gate, "connect", local):
                reader, writer = await asyncio.open_connection(gate.LOOP, adapter.sockets[0].getsockname()[1])
                writer.write(payload)
                await writer.drain()
                assert await asyncio.wait_for(reader.read(), 3) == payload
                assert names == ["www.instagram.com"]
                writer.close()

    with patch.object(socket, "getaddrinfo", side_effect=AssertionError):
        asyncio.run(run())
