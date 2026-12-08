"""Local-only helpers shared by multiplayer unittest modules (no test cases)."""

from __future__ import annotations

import hmac
import socket
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Callable

from game.multiplayer import (
    MemoryWorld,
    MultiplayerClient,
    MultiplayerServer,
    ProtocolError,
    ServerConfig,
    ServerIdentity,
    WorldBounds,
    receive_message,
    send_message,
    validate_client_message,
    validate_server_message,
)
from game.multiplayer.security import InviteStore, certificate_fingerprint, client_tls_context, normalize_fingerprint


class ServerRejected(ConnectionError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RawTLSClient:
    """Small raw protocol driver used to intentionally send cheating frames."""

    def __init__(self, server: MultiplayerServer, player: str, token: str, pin: str | None = None) -> None:
        self.server = server
        host, port = server.address
        self.transport = socket.create_connection((host, port), timeout=2.0)
        self.transport.settimeout(2.0)
        self.transport = client_tls_context().wrap_socket(self.transport, server_hostname=host)
        actual = certificate_fingerprint(self.transport.getpeercert(binary_form=True))
        if not hmac.compare_digest(actual, normalize_fingerprint(pin or server.fingerprint)):
            raise AssertionError("test helper received an unexpected certificate")
        send_message(self.transport, {"type": "join", "protocol": 1, "player": player, "token": token})
        while True:
            message = receive_message(self.transport, timeout=2.0)
            validate_server_message(message)
            if message["type"] == "error":
                raise ServerRejected(message["code"])
            if message["type"] == "snapshot_complete":
                break
        self.transport.settimeout(2.0)

    def send(self, message: dict[str, Any]) -> None:
        # Deliberately do not apply the client schema: authority tests must be
        # able to put forbidden fields on the real TLS wire.
        send_message(self.transport, message)

    def input(self, seq: int, move=(0.0, 0.0), yaw=0.0, actions=()) -> None:
        self.send({"type": "input", "seq": seq, "move": list(move), "yaw": yaw, "actions": list(actions)})

    def receive_until(
        self,
        predicate: Callable[[dict[str, Any]], bool],
        timeout: float = 3.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                message = receive_message(self.transport, timeout=min(0.2, max(0.01, deadline - time.monotonic())))
            except socket.timeout:
                continue
            validate_server_message(message)
            if predicate(message):
                return message
        raise AssertionError("timed out waiting for expected server message")

    def wait_ack(self, seq: int, timeout: float = 3.0) -> dict[str, Any]:
        message = self.receive_until(
            lambda item: item["type"] == "input_ack" and item["seq"] == seq,
            timeout,
        )
        self.assert_no_fatal_error(message)
        return message

    def wait_error(self, code: str, timeout: float = 3.0) -> dict[str, Any]:
        return self.receive_until(
            lambda item: item["type"] == "error" and item["code"] == code,
            timeout,
        )

    @staticmethod
    def assert_no_fatal_error(message: dict[str, Any]) -> None:
        if message["type"] == "error" and message["fatal"]:
            raise AssertionError(f"unexpected fatal server error: {message['code']}")

    def close(self) -> None:
        try:
            self.transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.transport.close()


class MultiplayerHarness(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        self.identity = ServerIdentity.load_or_generate(self.directory)
        self.credentials = InviteStore(self.directory / "invites.json")
        self.tokens = {
            "alice": self.credentials.issue("alice"),
            "bob": self.credentials.issue("bob"),
        }
        self.world = MemoryWorld(
            WorldBounds((-8, 0, -8), (8, 8, 8)),
            spawn=(0.5, 1.0, 0.5),
        )
        self.server: MultiplayerServer | None = None
        self.clients: list[Any] = []

    def start_server(self, config: ServerConfig | None = None, palette=("stone", "dirt", "grass_block", "planks", "glass"), world=None) -> MultiplayerServer:
        if world is not None:
            self.world = world
        self.server = MultiplayerServer(self.world, self.identity, self.credentials, config, palette)
        self.server.start("127.0.0.1", 0)
        return self.server

    def raw_client(self, player: str = "alice") -> RawTLSClient:
        assert self.server is not None
        client = RawTLSClient(self.server, player, self.tokens[player])
        self.clients.append(client)
        return client

    def client(self, player: str = "alice") -> MultiplayerClient:
        assert self.server is not None
        client = MultiplayerClient()
        client.join(*self.server.address, player, self.tokens[player], self.server.fingerprint)
        self.clients.append(client)
        return client

    def position(self, player: str = "alice") -> list[float]:
        assert self.server is not None
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            players = self.server.players()
            for snapshot in players:
                if snapshot["id"] == player:
                    return list(snapshot["position"])
            time.sleep(0.01)
        self.fail(f"player {player} is not active")

    def tearDown(self) -> None:
        for client in reversed(self.clients):
            try:
                client.close()
            except Exception:
                pass
        if self.server is not None:
            self.server.stop()
        self.temporary.cleanup()
