"""Authoritative fixed-tick TCP/TLS multiplayer server."""

from __future__ import annotations

import logging
import math
import queue
import select
import socket
import ssl
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Iterable

from .protocol import (
    MAX_ACTIONS_PER_INPUT,
    MAX_FRAME_BYTES,
    MAX_PLAYERS_PER_SNAPSHOT,
    PROTOCOL_VERSION,
    TICK_RATE,
    ConnectionClosed,
    ProtocolError,
    receive_message,
    send_message,
    validate_block_name,
    validate_client_message,
    validate_server_message,
)
from .security import InviteStore, ServerIdentity
from .world import (
    AuthoritativeWorld,
    BlockChange,
    BlockPosition,
    WorldAdapter,
    chunk_for_block,
)

DEFAULT_CREATIVE_PALETTE = ("stone", "dirt", "grass_block", "planks", "glass")
PLAYER_HALF_WIDTH = 0.3
PLAYER_HEIGHT = 1.8
PLAYER_EYE_HEIGHT = 1.62
FIXED_DT = 1.0 / TICK_RATE
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ServerConfig:
    """Resource and timeout limits for the standalone server core."""

    handshake_timeout: float = 5.0
    auth_timeout: float = 5.0
    read_timeout: float = 30.0
    max_frame_bytes: int = MAX_FRAME_BYTES
    max_players: int = 16
    max_pending_connections: int = 8
    input_queue_size: int = 32
    output_queue_size: int = 128
    input_messages_per_second: float = 40.0
    input_rate_burst: int = 80
    movement_speed: float = 4.5
    reach: float = 6.0
    initial_chunk_radius: int = 0

    def __post_init__(self) -> None:
        for name in ("handshake_timeout", "auth_timeout", "read_timeout"):
            value = getattr(self, name)
            if not 0.05 <= value <= 120.0:
                raise ValueError(f"{name} must be between 0.05 and 120 seconds")
        if not 1024 <= self.max_frame_bytes <= MAX_FRAME_BYTES:
            raise ValueError("invalid maximum frame size")
        if not 1 <= self.max_players <= MAX_PLAYERS_PER_SNAPSHOT:
            raise ValueError("max_players must be between 1 and 128")
        if not 1 <= self.max_pending_connections <= 128:
            raise ValueError("invalid pending connection limit")
        if not 1 <= self.input_queue_size <= 256 or not 1 <= self.output_queue_size <= 1024:
            raise ValueError("invalid queue limit")
        if not 1 <= self.input_messages_per_second <= 1000 or not 1 <= self.input_rate_burst <= 2000:
            raise ValueError("invalid input rate limit")
        if not 0.1 <= self.movement_speed <= 20.0 or not 1.0 <= self.reach <= 12.0:
            raise ValueError("invalid movement or reach limit")
        if not 0 <= self.initial_chunk_radius <= 4:
            raise ValueError("invalid initial chunk radius")


@dataclass
class PlayerState:
    name: str
    position: list[float]
    yaw: float = 0.0
    last_seq: int = 0

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.name,
            "position": list(self.position),
            "yaw": self.yaw,
            "last_seq": self.last_seq,
        }


@dataclass(eq=False)
class _Session:
    transport: ssl.SSLSocket
    player: PlayerState
    input_queue_size: int
    output_queue_size: int
    rate_limit: float
    rate_burst: int
    outgoing: queue.Queue[dict[str, Any]] = field(init=False)
    incoming: deque[dict[str, Any]] = field(init=False)
    lock: threading.RLock = field(default_factory=threading.RLock)
    send_lock: threading.Lock = field(default_factory=threading.Lock)
    closing: threading.Event = field(default_factory=threading.Event)
    active: bool = False
    writer: threading.Thread | None = None
    rate_tokens: float = field(init=False)
    rate_updated: float = field(default_factory=time.monotonic)

    def __post_init__(self) -> None:
        self.outgoing = queue.Queue(maxsize=self.output_queue_size)
        self.incoming = deque()
        self.rate_tokens = float(self.rate_burst)

    def allow_message(self, now: float) -> bool:
        with self.lock:
            elapsed = max(0.0, now - self.rate_updated)
            self.rate_updated = now
            self.rate_tokens = min(float(self.rate_burst), self.rate_tokens + elapsed * self.rate_limit)
            if self.rate_tokens < 1.0:
                return False
            self.rate_tokens -= 1.0
            return True

    def enqueue_input(self, message: dict[str, Any]) -> str | None:
        with self.lock:
            sequence = message["seq"]
            if sequence <= self.player.last_seq:
                return "non_monotonic_sequence"
            if len(self.incoming) >= self.input_queue_size:
                return "input_queue_full"
            self.player.last_seq = sequence
            self.incoming.append(message)
            return None

    def pop_input(self) -> dict[str, Any] | None:
        with self.lock:
            return self.incoming.popleft() if self.incoming else None

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return self.player.snapshot()

    def enqueue_output(self, message: dict[str, Any]) -> bool:
        if self.closing.is_set():
            return False
        try:
            self.outgoing.put_nowait(message)
            return True
        except queue.Full:
            logger.debug("multiplayer output queue full: %s", self.player.name)
            self.closing.set()
            try:
                self.transport.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return False


class MultiplayerServer:
    """A standalone authoritative server suitable for later scene integration.

    ``start`` binds and returns the actual ``(host, port)``; port zero is
    supported.  No rendering, audio or scene modules are imported.
    """

    def __init__(
        self,
        world: WorldAdapter | AuthoritativeWorld,
        identity: ServerIdentity,
        credentials: InviteStore,
        config: ServerConfig | None = None,
        creative_palette: Iterable[str] = DEFAULT_CREATIVE_PALETTE,
    ) -> None:
        self.world = world if isinstance(world, AuthoritativeWorld) else AuthoritativeWorld(world)
        self.identity = identity
        self.credentials = credentials
        self.config = config or ServerConfig()
        palette = tuple(creative_palette)
        if not 1 <= len(palette) <= 64 or len(set(palette)) != len(palette):
            raise ValueError("creative palette must contain 1-64 unique blocks")
        for block in palette:
            validate_block_name(block)
        self.creative_palette = palette
        self._listener: socket.socket | None = None
        self._tls_context: ssl.SSLContext | None = None
        self._address: tuple[str, int] | None = None
        self._stop = threading.Event()
        self._state_lock = threading.RLock()
        self._sessions: dict[str, _Session] = {}
        self._pending_connections = 0
        self._connection_threads: set[threading.Thread] = set()
        self._accept_thread: threading.Thread | None = None
        self._tick_thread: threading.Thread | None = None
        self._tick = 0
        self._started = False

    @property
    def address(self) -> tuple[str, int]:
        if self._address is None:
            raise RuntimeError("server has not started")
        return self._address

    @property
    def fingerprint(self) -> str:
        return self.identity.fingerprint

    @property
    def tick(self) -> int:
        return self._tick

    def start(self, host: str = "127.0.0.1", port: int = 0) -> tuple[str, int]:
        with self._state_lock:
            if self._started:
                raise RuntimeError("server is already started")
            if not 0 <= port <= 65535:
                raise ValueError("invalid TCP port")
            listener = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.bind((host, port))
                listener.listen(max(1, min(128, self.config.max_pending_connections + self.config.max_players)))
                listener.settimeout(0.25)
            except BaseException:
                listener.close()
                raise
            self._listener = listener
            bound = listener.getsockname()
            self._address = (str(bound[0]), int(bound[1]))
            self._tls_context = self.identity.server_context()
            self._stop.clear()
            self._started = True
            self._tick_thread = threading.Thread(target=self._tick_loop, name="multiplayer-tick", daemon=True)
            self._accept_thread = threading.Thread(target=self._accept_loop, name="multiplayer-accept", daemon=True)
            self._tick_thread.start()
            self._accept_thread.start()
            return self._address

    def stop(self) -> None:
        with self._state_lock:
            if not self._started:
                return
            self._started = False
            self._stop.set()
            listener = self._listener
            self._listener = None
            sessions = list(self._sessions.values())
            threads = list(self._connection_threads)
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        for session in sessions:
            self._shutdown_session(session)
        current = threading.current_thread()
        for thread in (self._accept_thread, self._tick_thread, *threads):
            if thread is not None and thread is not current:
                thread.join(timeout=max(1.0, self.config.read_timeout + 0.5))
        for session in sessions:
            writer = session.writer
            if writer is not None and writer is not current:
                writer.join(timeout=1.0)
        with self._state_lock:
            self._sessions.clear()
            self._connection_threads.clear()
            self._address = None

    def __enter__(self) -> "MultiplayerServer":
        if not self._started:
            self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.stop()

    def players(self) -> list[dict[str, Any]]:
        with self._state_lock:
            sessions = list(self._sessions.values())
        return [session.snapshot() for session in sessions if session.active and not session.closing.is_set()]

    def set_block(self, position: BlockPosition, block: str) -> int:
        """Trusted integration hook for server/world code, not a client API."""
        change = self.world.set_block(position, block)
        if change is not None:
            self._broadcast(change.as_message())
        return self.world.revision

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            listener = self._listener
            if listener is None:
                break
            try:
                raw_socket, _address = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self._state_lock:
                if self._stop.is_set():
                    raw_socket.close()
                    break
                if self._pending_connections >= self.config.max_pending_connections:
                    raw_socket.close()
                    continue
                self._pending_connections += 1
                thread = threading.Thread(
                    target=self._client_main,
                    args=(raw_socket,),
                    name="multiplayer-connection",
                    daemon=True,
                )
                self._connection_threads.add(thread)
                self._connection_threads = {item for item in self._connection_threads if item.is_alive() or item is thread}
            thread.start()

    def _client_main(self, raw_socket: socket.socket) -> None:
        session: _Session | None = None
        transport: ssl.SSLSocket | None = None
        try:
            raw_socket.settimeout(self.config.handshake_timeout)
            assert self._tls_context is not None
            transport = self._tls_context.wrap_socket(raw_socket, server_side=True)
            message = receive_message(
                transport,
                max_size=self.config.max_frame_bytes,
                timeout=self.config.auth_timeout,
            )
            validate_client_message(message)
            if message["type"] != "join":
                raise ProtocolError("join must be the first message", "expected_join")
            if not self.credentials.verify(message["player"], message["token"]):
                self._send_direct(transport, {"type": "error", "code": "authentication_failed", "fatal": True})
                return
            player_name = message["player"]
            player = PlayerState(player_name, list(self.world.spawn))
            session = _Session(
                transport=transport,
                player=player,
                input_queue_size=self.config.input_queue_size,
                output_queue_size=self.config.output_queue_size,
                rate_limit=self.config.input_messages_per_second,
                rate_burst=self.config.input_rate_burst,
            )
            with self._state_lock:
                if len(self._sessions) >= self.config.max_players:
                    self._send_direct(transport, {"type": "error", "code": "server_full", "fatal": True})
                    return
                if player_name in self._sessions:
                    self._send_direct(transport, {"type": "error", "code": "already_online", "fatal": True})
                    return
                self._sessions[player_name] = session
            self._send_initial_state(session)
            session.active = True
            transport.settimeout(self.config.read_timeout)
            session.writer = threading.Thread(
                target=self._writer_main,
                args=(session,),
                name=f"multiplayer-writer-{player_name}",
                daemon=True,
            )
            session.writer.start()
            self._read_loop(session)
        except socket.timeout:
            logger.debug("multiplayer peer timed out", exc_info=True)
            if session is not None:
                self._send_session_error(session, "read_timeout")
            elif transport is not None:
                self._send_direct_safely(transport, {"type": "error", "code": "read_timeout", "fatal": True})
        except ProtocolError as exc:
            logger.debug("multiplayer protocol rejection: %s", exc.code)
            if session is not None:
                self._send_session_error(session, exc.code)
            elif transport is not None:
                self._send_direct_safely(transport, {"type": "error", "code": exc.code, "fatal": True})
        except (ConnectionClosed, ConnectionError, ssl.SSLError, OSError, ValueError) as exc:
            # TLS failures and malformed credentials must not terminate accept/tick threads.
            logger.debug("multiplayer connection ended: %r", exc, exc_info=True)
        finally:
            if session is not None:
                self._close_session(session)
            else:
                try:
                    (transport or raw_socket).close()
                except OSError:
                    pass
            with self._state_lock:
                self._pending_connections = max(0, self._pending_connections - 1)
                self._connection_threads.discard(threading.current_thread())

    def _send_initial_state(self, session: _Session) -> None:
        # Keep one revision boundary across the complete initial transfer.  Once
        # active, every later mutation is queued as a delta for this session.
        with self.world._lock:
            revision = self.world.revision
            self._send_direct(
                session.transport,
                {
                    "type": "welcome",
                    "protocol": PROTOCOL_VERSION,
                    "player": session.player.name,
                    "tick_rate": TICK_RATE,
                    "spawn": list(self.world.spawn),
                    "world_revision": revision,
                    "chunk_size": self.world.chunk_size,
                    "creative_palette": list(self.creative_palette),
                },
            )
            chunks = self.world.initial_chunks(self.config.initial_chunk_radius)
            for chunk in chunks:
                self._send_direct(session.transport, self.world.snapshot(chunk).as_message())
            self._send_direct(
                session.transport,
                {"type": "snapshot_complete", "world_revision": revision, "chunks": len(chunks)},
            )
            session.active = True

    def _read_loop(self, session: _Session) -> None:
        last_message = time.monotonic()
        while not self._stop.is_set() and not session.closing.is_set():
            remaining = self.config.read_timeout - (time.monotonic() - last_message)
            if remaining <= 0:
                raise socket.timeout("multiplayer client read timeout")
            # Do not perform concurrent OpenSSL reads and writes on one
            # SSLSocket.  select lets the writer use the same lock while the
            # peer is idle; receive itself retains the full read timeout.
            readable, _, _ = select.select(
                [session.transport], [], [], min(0.05, remaining)
            )
            with session.send_lock:
                if not readable and not session.transport.pending():
                    continue
                message = receive_message(session.transport, max_size=self.config.max_frame_bytes)
            last_message = time.monotonic()
            validate_client_message(message)
            if message["type"] == "disconnect":
                logger.debug("multiplayer peer disconnected: %s", session.player.name)
                return
            if message["type"] != "input":
                raise ProtocolError("only input or disconnect is allowed after join")
            if not session.allow_message(time.monotonic()):
                logger.debug("rate limited multiplayer peer %s", session.player.name)
                self._send_session_error(session, "rate_limited")
                return
            error = session.enqueue_input(message)
            if error is not None:
                logger.debug("rejected multiplayer input %s: %s", session.player.name, error)
                self._send_session_error(session, error)
                return

    def _writer_main(self, session: _Session) -> None:
        while not session.closing.is_set() and not self._stop.is_set():
            try:
                message = session.outgoing.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                validate_server_message(message)
                with session.send_lock:
                    send_message(session.transport, message, max_size=self.config.max_frame_bytes)
            except (OSError, ValueError, ConnectionError) as exc:
                logger.debug("multiplayer writer ended: %r", exc, exc_info=True)
                session.closing.set()
                try:
                    session.transport.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                return

    def _send_direct(self, transport: ssl.SSLSocket, message: dict[str, Any]) -> None:
        validate_server_message(message)
        send_message(transport, message, max_size=self.config.max_frame_bytes)

    def _send_direct_safely(self, transport: ssl.SSLSocket, message: dict[str, Any]) -> None:
        try:
            self._send_direct(transport, message)
        except (OSError, ValueError, ConnectionError):
            pass

    def _send_session_error(self, session: _Session, code: str) -> None:
        try:
            with session.send_lock:
                self._send_direct(session.transport, {"type": "error", "code": code, "fatal": True})
        except (OSError, ValueError, ConnectionError):
            pass

    def _close_session(self, session: _Session) -> None:
        logger.debug("closing multiplayer peer %s (stop=%s)", session.player.name, self._stop.is_set())
        session.closing.set()
        with self._state_lock:
            if self._sessions.get(session.player.name) is session:
                del self._sessions[session.player.name]
        self._shutdown_session(session)
        writer = session.writer
        if writer is not None and writer is not threading.current_thread():
            writer.join(timeout=0.5)

    @staticmethod
    def _shutdown_session(session: _Session) -> None:
        session.closing.set()
        try:
            session.transport.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            session.transport.close()
        except OSError:
            pass

    def _broadcast(self, message: dict[str, Any]) -> None:
        with self._state_lock:
            sessions = list(self._sessions.values())
        for session in sessions:
            if session.active and not session.closing.is_set():
                session.enqueue_output(message)

    def _tick_loop(self) -> None:
        next_tick = time.monotonic()
        while not self._stop.is_set():
            self.tick_once()
            next_tick += FIXED_DT
            delay = next_tick - time.monotonic()
            if delay < -FIXED_DT * TICK_RATE:
                # Do not spiral through unbounded catch-up work after a stall.
                next_tick = time.monotonic()
                delay = 0.0
            self._stop.wait(max(0.0, delay))

    def tick_once(self) -> None:
        """Process at most one queued input per player, then replicate at 20 Hz."""
        self._tick += 1
        with self._state_lock:
            sessions = list(self._sessions.values())
        for session in sessions:
            if not session.active or session.closing.is_set():
                continue
            message = session.pop_input()
            if message is not None:
                self._process_input(session, message)
        snapshot = {
            "type": "players",
            "tick": self._tick,
            "players": [session.snapshot() for session in sessions if session.active and not session.closing.is_set()],
        }
        self._broadcast(snapshot)

    def _process_input(self, session: _Session, message: dict[str, Any]) -> None:
        results: list[dict[str, Any]] = []
        # World and player mutations are serialized so reach/collision checks and
        # their subsequent mutations cannot race another player's action.
        with self.world._lock:
            with session.lock:
                self._apply_movement(session.player, message["move"], message["yaw"])
            for index, action in enumerate(message["actions"][:MAX_ACTIONS_PER_INPUT]):
                ok, reason = self._apply_action(session, action)
                results.append({"index": index, "ok": ok, "reason": reason})
        session.enqueue_output({"type": "input_ack", "seq": message["seq"], "actions": results})

    def _apply_movement(self, player: PlayerState, move: list[float], yaw: float) -> None:
        forward, strafe = float(move[0]), float(move[1])
        length = math.hypot(forward, strafe)
        if length > 1.0:
            forward /= length
            strafe /= length
        radians = math.radians(yaw)
        # Forward is +Z at yaw zero; strafe is +X.
        dx = (strafe * math.cos(radians) - forward * math.sin(radians)) * self.config.movement_speed * FIXED_DT
        dz = (strafe * math.sin(radians) + forward * math.cos(radians)) * self.config.movement_speed * FIXED_DT
        player.yaw = yaw
        self._move_axis(player, 0, dx)
        self._move_axis(player, 2, dz)

    def _move_axis(self, player: PlayerState, axis: int, amount: float) -> None:
        if amount == 0.0:
            return
        # Substeps prevent a large (operator-configured) speed from tunnelling
        # through a one-block wall while preserving the fixed per-tick distance.
        steps = max(1, math.ceil(abs(amount) / 0.2))
        step = amount / steps
        for _ in range(steps):
            candidate = list(player.position)
            candidate[axis] += step
            candidate_tuple = tuple(candidate)
            if not self.world.bounds.contains_player(candidate_tuple, PLAYER_HALF_WIDTH, PLAYER_HEIGHT):
                break
            if self._player_collides(candidate_tuple):
                break
            player.position = candidate

    def _player_collides(self, position: tuple[float, float, float], ignore_solid: bool = False) -> bool:
        x, y, z = position
        epsilon = 1e-7
        minimum = (
            math.floor(x - PLAYER_HALF_WIDTH + epsilon),
            math.floor(y + epsilon),
            math.floor(z - PLAYER_HALF_WIDTH + epsilon),
        )
        maximum = (
            math.floor(x + PLAYER_HALF_WIDTH - epsilon),
            math.floor(y + PLAYER_HEIGHT - epsilon),
            math.floor(z + PLAYER_HALF_WIDTH - epsilon),
        )
        for block_x in range(minimum[0], maximum[0] + 1):
            for block_y in range(minimum[1], maximum[1] + 1):
                for block_z in range(minimum[2], maximum[2] + 1):
                    block_position = (block_x, block_y, block_z)
                    if not self.world.bounds.contains(block_position):
                        return True
                    block = self.world.adapter.get_block(block_position)
                    if not ignore_solid and self.world.adapter.is_solid(block):
                        return True
        return False

    def _apply_action(self, session: _Session, action: dict[str, Any]) -> tuple[bool, str]:
        target = tuple(action["target"])
        if not self.world.bounds.contains(target):
            return False, "out_of_bounds"
        with session.lock:
            eye = (
                session.player.position[0],
                session.player.position[1] + PLAYER_EYE_HEIGHT,
                session.player.position[2],
            )
        if not self._within_reach(eye, target):
            return False, "out_of_reach"
        block = self.world.adapter.get_block(target)
        if action["action"] == "break":
            if not self.world.adapter.is_breakable(block):
                return False, "unbreakable"
            if self.world.adapter.is_replaceable(block):
                return False, "nothing_to_break"
            change = self.world.set_block(target, "air")
        else:
            slot = action["slot"]
            if slot >= len(self.creative_palette):
                return False, "invalid_slot"
            if not self.world.adapter.is_replaceable(block):
                return False, "occupied"
            selected = self.creative_palette[slot]
            if self.world.adapter.is_solid(selected) and self._placement_intersects_player(target):
                return False, "intersects_player"
            change = self.world.set_block(target, selected)
        if change is None:
            return False, "no_change"
        self._broadcast(change.as_message())
        return True, "ok"

    def _within_reach(self, eye: tuple[float, float, float], target: BlockPosition) -> bool:
        # Distance to the nearest point on the unit block AABB, not to a client
        # claimed eye position, determines reach.
        distance_squared = 0.0
        for axis in range(3):
            nearest = min(max(eye[axis], float(target[axis])), float(target[axis] + 1))
            distance_squared += (eye[axis] - nearest) ** 2
        return distance_squared <= self.config.reach**2 + 1e-7

    def _placement_intersects_player(self, target: BlockPosition) -> bool:
        with self._state_lock:
            sessions = list(self._sessions.values())
        for session in sessions:
            if not session.active:
                continue
            with session.lock:
                x, y, z = session.player.position
            if (
                target[0] < x + PLAYER_HALF_WIDTH
                and target[0] + 1 > x - PLAYER_HALF_WIDTH
                and target[1] < y + PLAYER_HEIGHT
                and target[1] + 1 > y
                and target[2] < z + PLAYER_HALF_WIDTH
                and target[2] + 1 > z - PLAYER_HALF_WIDTH
            ):
                return True
        return False


def start_server(
    world: WorldAdapter | AuthoritativeWorld,
    identity: ServerIdentity,
    credentials: InviteStore,
    host: str = "127.0.0.1",
    port: int = 0,
    config: ServerConfig | None = None,
    creative_palette: Iterable[str] = DEFAULT_CREATIVE_PALETTE,
) -> MultiplayerServer:
    """Construct and start a server, returning it with its bound address set."""
    server = MultiplayerServer(world, identity, credentials, config, creative_palette)
    server.start(host, port)
    return server
