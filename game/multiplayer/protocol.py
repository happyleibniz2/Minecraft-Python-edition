"""Strict, length-prefixed JSON wire protocol for multiplayer.

The protocol deliberately has no object deserialization hooks.  Every frame is a
four-byte big-endian length followed by one UTF-8 JSON object.  Endpoint-specific
validators below reject unknown fields instead of silently ignoring them.
"""

from __future__ import annotations

import json
import math
import re
import socket
import struct
from typing import Any, Mapping

PROTOCOL_VERSION = 1
TICK_RATE = 20
MAX_FRAME_BYTES = 256 * 1024
MAX_ACTIONS_PER_INPUT = 4
MAX_JSON_DEPTH = 24
MAX_PLAYERS_PER_SNAPSHOT = 128
_HEADER = struct.Struct("!I")
_PLAYER_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_BLOCK_RE = re.compile(r"^[a-z0-9_.:-]{1,64}$")
_CODE_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_INT_MIN = -(2**63)
_INT_MAX = 2**63 - 1
_COORDINATE_LIMIT = 2**30


class ProtocolError(ValueError):
    """A peer sent malformed or disallowed protocol data."""

    def __init__(self, message: str, code: str = "invalid_message") -> None:
        super().__init__(message)
        self.code = code


class FrameTooLarge(ProtocolError):
    def __init__(self, size: int, maximum: int) -> None:
        super().__init__(f"frame size {size} exceeds {maximum}", "frame_too_large")


class ConnectionClosed(ConnectionError):
    """The transport closed in the middle of a frame or between frames."""


def validate_player_name(value: Any) -> str:
    if not isinstance(value, str) or not _PLAYER_RE.fullmatch(value):
        raise ProtocolError("player names must be 1-16 ASCII letters, digits or underscores", "invalid_player")
    return value


def validate_invite_token(value: Any) -> str:
    if not isinstance(value, str) or not _TOKEN_RE.fullmatch(value):
        raise ProtocolError("invite token has an invalid encoding", "invalid_token")
    return value


def validate_block_name(value: Any) -> str:
    if not isinstance(value, str) or not _BLOCK_RE.fullmatch(value):
        raise ProtocolError("invalid internal block name", "invalid_block")
    return value


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _check_tree(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise ProtocolError("JSON nesting is too deep", "invalid_json")
    if value is None or isinstance(value, bool):
        return
    if isinstance(value, str):
        if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
            raise ProtocolError("unpaired Unicode surrogate", "invalid_json")
        return
    if _is_int(value):
        if not _INT_MIN <= value <= _INT_MAX:
            raise ProtocolError("JSON integer is out of range", "invalid_json")
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ProtocolError("non-finite JSON number", "invalid_json")
        return
    if isinstance(value, list):
        for item in value:
            _check_tree(item, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProtocolError("JSON object keys must be strings", "invalid_json")
            _check_tree(key, depth + 1)
            _check_tree(item, depth + 1)
        return
    raise ProtocolError(f"unsupported JSON value: {type(value).__name__}", "invalid_json")


def _object_without_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError(f"duplicate JSON key: {key}", "invalid_json")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ProtocolError(f"non-finite JSON constant: {value}", "invalid_json")


def encode_message(message: Mapping[str, Any], max_size: int = MAX_FRAME_BYTES) -> bytes:
    """Return a complete length-prefixed frame after strict JSON checks."""
    if not isinstance(message, Mapping):
        raise ProtocolError("top-level message must be an object")
    if not isinstance(message, dict):
        message = dict(message)
    _check_tree(message)
    try:
        payload = json.dumps(
            message,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8", "strict")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ProtocolError("message is not strict JSON", "invalid_json") from exc
    if not payload:
        raise ProtocolError("empty JSON payload", "invalid_json")
    if len(payload) > max_size:
        raise FrameTooLarge(len(payload), max_size)
    return _HEADER.pack(len(payload)) + payload


def decode_message(payload: bytes, max_size: int = MAX_FRAME_BYTES) -> dict[str, Any]:
    if not isinstance(payload, bytes):
        raise ProtocolError("frame payload must be bytes", "invalid_frame")
    if len(payload) > max_size:
        raise FrameTooLarge(len(payload), max_size)
    if not payload:
        raise ProtocolError("empty JSON payload", "invalid_json")
    try:
        text = payload.decode("utf-8", "strict")
        value = json.loads(
            text,
            object_pairs_hook=_object_without_duplicates,
            parse_constant=_invalid_constant,
        )
    except ProtocolError:
        raise
    except (UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ProtocolError("malformed JSON payload", "invalid_json") from exc
    _check_tree(value)
    if not isinstance(value, dict):
        raise ProtocolError("top-level message must be an object")
    return value


def _receive_exact(transport: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        try:
            chunk = transport.recv(size - len(chunks))
        except socket.timeout:
            raise
        if not chunk:
            raise ConnectionClosed("peer closed the connection")
        chunks.extend(chunk)
    return bytes(chunks)


def receive_message(
    transport: socket.socket,
    max_size: int = MAX_FRAME_BYTES,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Receive exactly one bounded frame, optionally with a per-call timeout."""
    previous_timeout = transport.gettimeout()
    if timeout is not None:
        transport.settimeout(timeout)
    try:
        header = _receive_exact(transport, _HEADER.size)
        (size,) = _HEADER.unpack(header)
        if size == 0:
            raise ProtocolError("zero-length frame", "invalid_frame")
        if size > max_size:
            raise FrameTooLarge(size, max_size)
        return decode_message(_receive_exact(transport, size), max_size=max_size)
    finally:
        if timeout is not None:
            try:
                transport.settimeout(previous_timeout)
            except OSError:
                pass


def send_message(
    transport: socket.socket,
    message: Mapping[str, Any],
    max_size: int = MAX_FRAME_BYTES,
) -> None:
    """Encode and synchronously send one complete frame."""
    frame = encode_message(message, max_size=max_size)
    transport.sendall(frame)


def _keys(message: Mapping[str, Any], required: set[str], optional: set[str] | None = None) -> None:
    optional = optional or set()
    actual = set(message)
    if not required.issubset(actual) or not actual.issubset(required | optional):
        raise ProtocolError(
            f"invalid fields for {message.get('type', 'unknown')}: {sorted(actual)}",
            "invalid_fields",
        )


def _integer(value: Any, minimum: int, maximum: int, field: str) -> int:
    if not _is_int(value) or not minimum <= value <= maximum:
        raise ProtocolError(f"invalid integer field: {field}", "invalid_field")
    return value


def _number(value: Any, minimum: float, maximum: float, field: str) -> float:
    if not _is_number(value) or not minimum <= value <= maximum:
        raise ProtocolError(f"invalid numeric field: {field}", "invalid_field")
    return value


def _position(value: Any, field: str = "position") -> list[int]:
    if not isinstance(value, list) or len(value) != 3:
        raise ProtocolError(f"{field} must contain three integers", "invalid_field")
    for coordinate in value:
        _integer(coordinate, -_COORDINATE_LIMIT, _COORDINATE_LIMIT, field)
    return value


def _chunk_position(value: Any) -> list[int]:
    if not isinstance(value, list) or len(value) != 3:
        raise ProtocolError("chunk must contain three integers", "invalid_field")
    for coordinate in value:
        _integer(coordinate, -_COORDINATE_LIMIT // 16, _COORDINATE_LIMIT // 16, "chunk")
    return value


def _float_vector(value: Any, field: str) -> list[float]:
    if not isinstance(value, list) or len(value) != 3:
        raise ProtocolError(f"{field} must contain three numbers", "invalid_field")
    for coordinate in value:
        _number(coordinate, -float(_COORDINATE_LIMIT), float(_COORDINATE_LIMIT), field)
    return value


def _action(value: Any) -> None:
    if not isinstance(value, dict) or not isinstance(value.get("action"), str):
        raise ProtocolError("invalid action", "invalid_action")
    kind = value["action"]
    if kind == "break":
        _keys(value, {"action", "target"})
        _position(value["target"], "target")
    elif kind == "place":
        _keys(value, {"action", "target", "slot"})
        _position(value["target"], "target")
        _integer(value["slot"], 0, 63, "slot")
    else:
        raise ProtocolError("unknown action", "invalid_action")


def validate_client_message(message: Any) -> dict[str, Any]:
    """Validate the complete client-to-server schema, including unknown keys."""
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("missing message type")
    kind = message["type"]
    if kind == "join":
        _keys(message, {"type", "protocol", "player", "token"})
        if message["protocol"] != PROTOCOL_VERSION or not _is_int(message["protocol"]):
            raise ProtocolError("unsupported protocol version", "protocol_mismatch")
        validate_player_name(message["player"])
        validate_invite_token(message["token"])
    elif kind == "input":
        _keys(message, {"type", "seq", "move", "yaw", "actions"})
        _integer(message["seq"], 1, _INT_MAX, "seq")
        if not isinstance(message["move"], list) or len(message["move"]) != 2:
            raise ProtocolError("move must contain forward and strafe", "invalid_field")
        for component in message["move"]:
            _number(component, -1.0, 1.0, "move")
        _number(message["yaw"], -1_000_000.0, 1_000_000.0, "yaw")
        if not isinstance(message["actions"], list) or len(message["actions"]) > MAX_ACTIONS_PER_INPUT:
            raise ProtocolError("too many actions", "invalid_action")
        for action in message["actions"]:
            _action(action)
    elif kind == "disconnect":
        _keys(message, {"type"})
    else:
        raise ProtocolError("unknown client message type", "unknown_message")
    return message


def validate_server_message(message: Any) -> dict[str, Any]:
    """Validate every server-to-client message received by the client core."""
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("missing message type")
    kind = message["type"]
    if kind == "welcome":
        _keys(
            message,
            {
                "type", "protocol", "player", "tick_rate", "spawn", "world_revision",
                "chunk_size", "creative_palette",
            },
        )
        if message["protocol"] != PROTOCOL_VERSION or not _is_int(message["protocol"]):
            raise ProtocolError("unsupported protocol version", "protocol_mismatch")
        validate_player_name(message["player"])
        if message["tick_rate"] != TICK_RATE:
            raise ProtocolError("server is not using the fixed 20 Hz tick rate", "protocol_mismatch")
        _float_vector(message["spawn"], "spawn")
        _integer(message["world_revision"], 0, _INT_MAX, "world_revision")
        _integer(message["chunk_size"], 1, 32, "chunk_size")
        if not isinstance(message["creative_palette"], list) or not 1 <= len(message["creative_palette"]) <= 64:
            raise ProtocolError("invalid creative palette", "invalid_field")
        for block in message["creative_palette"]:
            validate_block_name(block)
    elif kind == "snapshot_complete":
        _keys(message, {"type", "world_revision", "chunks"})
        _integer(message["world_revision"], 0, _INT_MAX, "world_revision")
        _integer(message["chunks"], 0, 4096, "chunks")
    elif kind == "chunk_snapshot":
        _keys(message, {"type", "chunk", "revision", "world_revision", "size", "palette", "runs"})
        _chunk_position(message["chunk"])
        _integer(message["revision"], 0, _INT_MAX, "revision")
        _integer(message["world_revision"], 0, _INT_MAX, "world_revision")
        size = _integer(message["size"], 1, 32, "size")
        palette = message["palette"]
        runs = message["runs"]
        if not isinstance(palette, list) or not 1 <= len(palette) <= size**3:
            raise ProtocolError("invalid chunk palette", "invalid_chunk")
        for block in palette:
            validate_block_name(block)
        if not isinstance(runs, list) or not 1 <= len(runs) <= size**3:
            raise ProtocolError("invalid chunk runs", "invalid_chunk")
        total = 0
        for run in runs:
            if not isinstance(run, list) or len(run) != 2:
                raise ProtocolError("invalid chunk run", "invalid_chunk")
            _integer(run[0], 0, len(palette) - 1, "palette_index")
            _integer(run[1], 1, size**3, "run_length")
            total += run[1]
        if total != size**3:
            raise ProtocolError("chunk runs do not fill the chunk", "invalid_chunk")
    elif kind == "block_delta":
        _keys(message, {"type", "position", "block", "revision", "chunk", "chunk_revision"})
        position = _position(message["position"])
        validate_block_name(message["block"])
        _integer(message["revision"], 1, _INT_MAX, "revision")
        _chunk_position(message["chunk"])
        _integer(message["chunk_revision"], 1, _INT_MAX, "chunk_revision")
        if not isinstance(message["chunk"], list) or len(message["chunk"]) != 3:
            raise ProtocolError("invalid delta chunk", "invalid_field")
        # The server uses the negotiated chunk size.  The client additionally
        # verifies this relationship once it knows that size.
        if any(not _is_int(coordinate) for coordinate in position):
            raise ProtocolError("invalid delta position", "invalid_field")
    elif kind == "players":
        _keys(message, {"type", "tick", "players"})
        _integer(message["tick"], 0, _INT_MAX, "tick")
        players = message["players"]
        if not isinstance(players, list) or len(players) > MAX_PLAYERS_PER_SNAPSHOT:
            raise ProtocolError("too many remote players", "invalid_field")
        seen: set[str] = set()
        for player in players:
            if not isinstance(player, dict):
                raise ProtocolError("invalid remote player", "invalid_field")
            _keys(player, {"id", "position", "yaw", "last_seq"})
            name = validate_player_name(player["id"])
            if name in seen:
                raise ProtocolError("duplicate remote player", "invalid_field")
            seen.add(name)
            _float_vector(player["position"], "position")
            _number(player["yaw"], -1_000_000.0, 1_000_000.0, "yaw")
            _integer(player["last_seq"], 0, _INT_MAX, "last_seq")
    elif kind == "input_ack":
        _keys(message, {"type", "seq", "actions"})
        _integer(message["seq"], 1, _INT_MAX, "seq")
        results = message["actions"]
        if not isinstance(results, list) or len(results) > MAX_ACTIONS_PER_INPUT:
            raise ProtocolError("invalid action acknowledgements", "invalid_field")
        for result in results:
            if not isinstance(result, dict):
                raise ProtocolError("invalid action acknowledgement", "invalid_field")
            _keys(result, {"index", "ok", "reason"})
            _integer(result["index"], 0, MAX_ACTIONS_PER_INPUT - 1, "index")
            if not isinstance(result["ok"], bool) or not isinstance(result["reason"], str):
                raise ProtocolError("invalid action acknowledgement", "invalid_field")
            if not _CODE_RE.fullmatch(result["reason"]):
                raise ProtocolError("invalid action reason", "invalid_field")
    elif kind == "error":
        _keys(message, {"type", "code", "fatal"})
        if not isinstance(message["code"], str) or not _CODE_RE.fullmatch(message["code"]):
            raise ProtocolError("invalid error code", "invalid_field")
        if not isinstance(message["fatal"], bool):
            raise ProtocolError("invalid error severity", "invalid_field")
    else:
        raise ProtocolError("unknown server message type", "unknown_message")
    return message


def break_action(target: tuple[int, int, int] | list[int]) -> dict[str, Any]:
    """Construct a break request; the server still performs every check."""
    return {"action": "break", "target": list(target)}


def place_action(target: tuple[int, int, int] | list[int], slot: int) -> dict[str, Any]:
    """Request a server-palette slot, never a client-supplied block name."""
    return {"action": "place", "target": list(target), "slot": slot}
