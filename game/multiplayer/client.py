"""Certificate-pinned TLS client and scene-independent replicated state."""

from __future__ import annotations

import hmac
import logging
import select
import socket
import ssl
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from .protocol import (
    MAX_FRAME_BYTES,
    ConnectionClosed,
    ProtocolError,
    receive_message,
    send_message,
    validate_client_message,
    validate_server_message,
)
from .security import (
    AuthenticationError,
    CertificatePinMismatch,
    certificate_fingerprint as fingerprint_der_certificate,
    client_tls_context,
    normalize_fingerprint,
)
from .world import (
    ChunkPosition,
    ChunkSnapshot,
    block_index,
    chunk_for_block,
    position_for_index,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ClientConfig:
    connect_timeout: float = 5.0
    handshake_timeout: float = 5.0
    read_timeout: float = 15.0
    max_frame_bytes: int = MAX_FRAME_BYTES
    event_queue_size: int = 256

    def __post_init__(self) -> None:
        for name in ("connect_timeout", "handshake_timeout", "read_timeout"):
            value = getattr(self, name)
            if not 0.05 <= value <= 120.0:
                raise ValueError(f"{name} must be between 0.05 and 120 seconds")
        if not 1024 <= self.max_frame_bytes <= MAX_FRAME_BYTES:
            raise ValueError("invalid maximum frame size")
        if not 1 <= self.event_queue_size <= 4096:
            raise ValueError("invalid event queue size")


@dataclass
class ClientChunk:
    chunk: ChunkPosition
    revision: int
    world_revision: int
    size: int
    blocks: list[str]

    def copy(self) -> "ClientChunk":
        return ClientChunk(self.chunk, self.revision, self.world_revision, self.size, list(self.blocks))


class ClientState:
    """Thread-safe block, chunk and remote-player state; no scene dependency."""

    def __init__(self, event_queue_size: int) -> None:
        self.condition = threading.Condition(threading.RLock())
        self.player: str | None = None
        self.spawn: tuple[float, float, float] | None = None
        self.creative_palette: tuple[str, ...] = ()
        self.chunk_size = 16
        self.world_revision = 0
        self.tick = 0
        self.ready = False
        self.connected = False
        self.last_error: str | None = None
        self.chunks: dict[ChunkPosition, ClientChunk] = {}
        self.blocks: dict[tuple[int, int, int], str] = {}
        self.players: dict[str, dict[str, Any]] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=event_queue_size)
        self.dropped_events = 0

    def _event(self, message: dict[str, Any]) -> None:
        if len(self._events) == self._events.maxlen:
            self.dropped_events += 1
        self._events.append(message)

    def apply(self, message: dict[str, Any]) -> None:
        kind = message["type"]
        with self.condition:
            if kind == "welcome":
                self.player = message["player"]
                self.spawn = tuple(message["spawn"])
                self.creative_palette = tuple(message["creative_palette"])
                self.chunk_size = message["chunk_size"]
                self.world_revision = max(self.world_revision, message["world_revision"])
            elif kind == "chunk_snapshot":
                if message["size"] != self.chunk_size:
                    raise ProtocolError("snapshot uses an unnegotiated chunk size", "invalid_chunk")
                chunk = tuple(message["chunk"])
                incoming = ClientChunk(
                    chunk=chunk,
                    revision=message["revision"],
                    world_revision=message["world_revision"],
                    size=message["size"],
                    blocks=ChunkSnapshot(
                        chunk=chunk,
                        revision=message["revision"],
                        world_revision=message["world_revision"],
                        size=message["size"],
                        palette=tuple(message["palette"]),
                        runs=tuple(tuple(run) for run in message["runs"]),
                    ).decode_blocks(),
                )
                current = self.chunks.get(chunk)
                if current is None and len(self.chunks) >= 1024:
                    raise ProtocolError("too many replicated chunks", "chunk_limit")
                if current is None or incoming.revision >= current.revision:
                    for position in [key for key in self.blocks if chunk_for_block(key, self.chunk_size) == chunk]:
                        del self.blocks[position]
                    self.chunks[chunk] = incoming
                    for index, block in enumerate(incoming.blocks):
                        if block != "air":
                            self.blocks[position_for_index(index, chunk, self.chunk_size)] = block
                self.world_revision = max(self.world_revision, incoming.world_revision)
            elif kind == "snapshot_complete":
                self.world_revision = max(self.world_revision, message["world_revision"])
                self.ready = True
                self._event(message)
            elif kind == "block_delta":
                revision = message["revision"]
                if revision <= self.world_revision:
                    return
                position = tuple(message["position"])
                chunk_position = tuple(message["chunk"])
                if chunk_for_block(position, self.chunk_size) != chunk_position:
                    raise ProtocolError("block delta has the wrong chunk", "invalid_chunk")
                self.world_revision = revision
                if message["block"] == "air":
                    self.blocks.pop(position, None)
                else:
                    self.blocks[position] = message["block"]
                chunk = self.chunks.get(chunk_position)
                if chunk is not None and message["chunk_revision"] > chunk.revision:
                    chunk.blocks[block_index(position, chunk_position, self.chunk_size)] = message["block"]
                    chunk.revision = message["chunk_revision"]
                    chunk.world_revision = revision
                self._event(message)
            elif kind == "players":
                self.tick = max(self.tick, message["tick"])
                self.players = {
                    player["id"]: {
                        "id": player["id"],
                        "position": list(player["position"]),
                        "yaw": player["yaw"],
                        "last_seq": player["last_seq"],
                    }
                    for player in message["players"]
                }
            elif kind == "input_ack":
                self._event(message)
            elif kind == "error":
                self.last_error = message["code"]
                self._event(message)
            self.condition.notify_all()

    def mark_connected(self) -> None:
        with self.condition:
            self.connected = True
            self.condition.notify_all()

    def mark_disconnected(self, error: str | None = None) -> None:
        with self.condition:
            self.connected = False
            if error is not None:
                self.last_error = error
            self.condition.notify_all()

    def drain_events(self) -> list[dict[str, Any]]:
        with self.condition:
            events = list(self._events)
            self._events.clear()
            return events

    def get_block(self, position: tuple[int, int, int]) -> str:
        with self.condition:
            return self.blocks.get(position, "air")

    def get_chunk(self, chunk: ChunkPosition) -> ClientChunk | None:
        with self.condition:
            value = self.chunks.get(chunk)
            return value.copy() if value is not None else None

    def remote_players(self) -> dict[str, dict[str, Any]]:
        with self.condition:
            return {
                name: {**player, "position": list(player["position"])}
                for name, player in self.players.items()
                if name != self.player
            }

    def snapshot(self) -> dict[str, Any]:
        with self.condition:
            return {
                "player": self.player,
                "spawn": self.spawn,
                "creative_palette": self.creative_palette,
                "chunk_size": self.chunk_size,
                "world_revision": self.world_revision,
                "tick": self.tick,
                "ready": self.ready,
                "connected": self.connected,
                "last_error": self.last_error,
                "chunks": {
                    chunk: {"revision": state.revision, "world_revision": state.world_revision, "size": state.size}
                    for chunk, state in self.chunks.items()
                },
                "blocks": dict(self.blocks),
                "players": self.remote_players(),
                "dropped_events": self.dropped_events,
            }


class MultiplayerClient:
    """Synchronous join API followed by a bounded background reader."""

    def __init__(self, config: ClientConfig | None = None) -> None:
        self.config = config or ClientConfig()
        self.state = ClientState(self.config.event_queue_size)
        self._transport: ssl.SSLSocket | None = None
        self._reader: threading.Thread | None = None
        self._send_lock = threading.Lock()
        self._io_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._closing = threading.Event()
        self._next_sequence = 1
        self._yaw = 0.0
        self._join_attempted = False
        self.peer_fingerprint: str | None = None

    @property
    def connected(self) -> bool:
        return self.state.connected

    @property
    def tls_version(self) -> str | None:
        transport = self._transport
        return transport.version() if transport is not None else None

    def join(
        self,
        host: str,
        port: int,
        player: str,
        invite_token: str,
        certificate_fingerprint: str,
    ) -> "MultiplayerClient":
        """Connect, pin the certificate, then send the invite and load chunks.

        The pin comparison intentionally occurs after the TLS handshake but
        before the first application frame containing the invite token.
        """
        with self._lifecycle_lock:
            if self._join_attempted:
                raise RuntimeError("a client instance is single-use; create a new client to rejoin")
            self._join_attempted = True
            expected_pin = normalize_fingerprint(certificate_fingerprint)
            join_message = {
                "type": "join",
                "protocol": 1,
                "player": player,
                "token": invite_token,
            }
            validate_client_message(join_message)
            raw: socket.socket | None = None
            transport: ssl.SSLSocket | None = None
            try:
                raw = socket.create_connection((host, port), timeout=self.config.connect_timeout)
                raw.settimeout(self.config.handshake_timeout)
                transport = client_tls_context().wrap_socket(raw, server_hostname=host)
                der = transport.getpeercert(binary_form=True)
                actual_pin = fingerprint_der_certificate(der)
                self.peer_fingerprint = actual_pin
                if not hmac.compare_digest(actual_pin, expected_pin):
                    transport.close()
                    self._transport = None
                    raise CertificatePinMismatch("server certificate fingerprint does not match the trusted pin")
                # No application data is sent before this point.
                send_message(transport, join_message, max_size=self.config.max_frame_bytes)
                while not self.state.ready:
                    message = receive_message(
                        transport,
                        max_size=self.config.max_frame_bytes,
                        timeout=self.config.handshake_timeout,
                    )
                    validate_server_message(message)
                    if message["type"] == "error":
                        if message["code"] == "authentication_failed":
                            raise AuthenticationError("invalid player or invite token")
                        raise ConnectionError(f"server rejected join: {message['code']}")
                    if not self.state.chunks and self.state.player is None and message["type"] != "welcome":
                        raise ProtocolError("welcome must precede snapshots", "expected_welcome")
                    self.state.apply(message)
                if self.state.player != player:
                    raise ProtocolError("welcome player does not match join", "invalid_player")
                self._transport = transport
                transport.settimeout(self.config.read_timeout)
                self._closing.clear()
                self.state.mark_connected()
                self._reader = threading.Thread(
                    target=self._reader_main,
                    name=f"multiplayer-reader-{player}",
                    daemon=True,
                )
                self._reader.start()
                return self
            except BaseException:
                if transport is not None:
                    try:
                        transport.close()
                    except OSError:
                        pass
                elif raw is not None:
                    try:
                        raw.close()
                    except OSError:
                        pass
                self._transport = None
                self.state.mark_disconnected()
                raise

    def _reader_main(self) -> None:
        transport = self._transport
        if transport is None:
            return
        error: str | None = None
        last_message = time.monotonic()
        try:
            while not self._closing.is_set():
                remaining = self.config.read_timeout - (time.monotonic() - last_message)
                if remaining <= 0:
                    raise socket.timeout("multiplayer server read timeout")
                readable, _, _ = select.select([transport], [], [], min(0.05, remaining))
                # OpenSSL operations are serialized with send_input.  select
                # keeps the lock available to outbound input while idle.
                with self._io_lock:
                    if not readable and not transport.pending():
                        continue
                    message = receive_message(transport, max_size=self.config.max_frame_bytes)
                last_message = time.monotonic()
                validate_server_message(message)
                self.state.apply(message)
                if message["type"] == "error" and message["fatal"]:
                    error = message["code"]
                    break
        except socket.timeout:
            logger.debug("client read timed out", exc_info=True)
            error = "read_timeout"
        except (ConnectionClosed, ConnectionError, ssl.SSLError, OSError) as exc:
            logger.debug("client transport ended: %r", exc, exc_info=True)
            if not self._closing.is_set():
                error = "connection_lost"
        except ProtocolError as exc:
            logger.debug("client protocol rejection: %s", exc.code)
            error = exc.code
        finally:
            self._closing.set()
            try:
                transport.close()
            except OSError:
                pass
            self.state.mark_disconnected(error)

    def send_input(
        self,
        move: tuple[float, float] = (0.0, 0.0),
        yaw: float | None = None,
        actions: Iterable[dict[str, Any]] = (),
        seq: int | None = None,
    ) -> int:
        """Send one server-checked input; no position or inventory arguments exist."""
        with self._send_lock:
            transport = self._transport
            if transport is None or not self.state.connected:
                raise ConnectionError("client is not connected")
            if seq is None:
                seq = self._next_sequence
            if seq < self._next_sequence:
                raise ValueError("input sequences must be strictly increasing")
            self._next_sequence = seq + 1
            if yaw is None:
                yaw = self._yaw
            message = {
                "type": "input",
                "seq": seq,
                "move": list(move),
                "yaw": yaw,
                "actions": list(actions),
            }
            validate_client_message(message)
            with self._io_lock:
                send_message(transport, message, max_size=self.config.max_frame_bytes)
            self._yaw = float(yaw)
            return seq

    def wait_for(self, predicate: Callable[["MultiplayerClient"], bool], timeout: float = 3.0) -> bool:
        """Wait until a state predicate is true, returning false on timeout."""
        deadline = time.monotonic() + timeout
        with self.state.condition:
            while True:
                if predicate(self):
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.state.condition.wait(remaining)

    def drain_events(self) -> list[dict[str, Any]]:
        return self.state.drain_events()

    def close(self) -> None:
        transport = self._transport
        if transport is None:
            return
        self._closing.set()
        if self.state.connected:
            try:
                with self._send_lock:
                    with self._io_lock:
                        transport.settimeout(0.2)
                        send_message(
                            transport,
                            {"type": "disconnect"},
                            max_size=self.config.max_frame_bytes,
                        )
            except (OSError, ValueError, ConnectionError):
                pass
        try:
            transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            transport.close()
        except OSError:
            pass
        reader = self._reader
        if reader is not None and reader is not threading.current_thread():
            reader.join(timeout=1.0)
        self.state.mark_disconnected()
        self._transport = None

    def __enter__(self) -> "MultiplayerClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()


def join_server(
    host: str,
    port: int,
    player: str,
    invite_token: str,
    certificate_fingerprint: str,
    config: ClientConfig | None = None,
) -> MultiplayerClient:
    """Construct, join and return a connected client."""
    client = MultiplayerClient(config)
    return client.join(host, port, player, invite_token, certificate_fingerprint)
