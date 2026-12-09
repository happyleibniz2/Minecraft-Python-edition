"""Strict wire-format, schema and replication tests for multiplayer."""

from __future__ import annotations

import json
import math
import socket
import struct
import subprocess
import sys
import unittest

from game.multiplayer import (
    MAX_FRAME_BYTES,
    AuthoritativeWorld,
    ConnectionClosed,
    FrameTooLarge,
    MemoryWorld,
    ProtocolError,
    WorldBounds,
    break_action,
    decode_message,
    encode_message,
    place_action,
    receive_message,
    send_message,
    validate_client_message,
    validate_server_message,
)
from game.multiplayer.world import block_index, position_for_index


class StrictJSONTests(unittest.TestCase):
    def test_round_trip_is_one_strict_canonical_json_frame(self) -> None:
        frame = encode_message({"type": "disconnect", "unused": [1, True, None]})
        self.assertEqual(struct.unpack("!I", frame[:4])[0], len(frame) - 4)
        self.assertEqual(decode_message(frame[4:]), {"type": "disconnect", "unused": [1, True, None]})
        self.assertNotIn(b" ", frame)
        self.assertNotIn(b"__reduce__", frame)

    def test_top_level_must_be_an_object(self) -> None:
        for value in ([], "text", 1, None, True):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                encode_message(value)  # type: ignore[arg-type]
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                decode_message(json.dumps(value).encode())

    def test_duplicate_keys_are_rejected_at_every_depth(self) -> None:
        for payload in (
            b'{"type":"input","type":"disconnect"}',
            b'{"type":"x","nested":{"a":1,"a":2}}',
        ):
            with self.subTest(payload=payload), self.assertRaises(ProtocolError) as caught:
                decode_message(payload)
            self.assertEqual(caught.exception.code, "invalid_json")

    def test_non_finite_numbers_are_rejected(self) -> None:
        for payload in (b'{"n":NaN}', b'{"n":Infinity}', b'{"n":-Infinity}'):
            with self.subTest(payload=payload), self.assertRaises(ProtocolError):
                decode_message(payload)
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                encode_message({"n": value})

    def test_malformed_utf8_trailing_data_and_empty_frames_are_rejected(self) -> None:
        for payload in (b"", b"\xff", b'{"type":"disconnect"} garbage', b"null"):
            with self.subTest(payload=payload), self.assertRaises(ProtocolError):
                decode_message(payload)

    def test_unpaired_surrogate_and_non_string_keys_are_rejected(self) -> None:
        with self.assertRaises(ProtocolError):
            decode_message(b'{"type":"\\ud800"}')
        with self.assertRaises(ProtocolError):
            encode_message({1: "not a string key"})  # type: ignore[dict-item]

    def test_excessive_depth_and_integer_size_are_bounded(self) -> None:
        nested = current = {}
        for _ in range(30):
            current["child"] = {}
            current = current["child"]
        with self.assertRaises(ProtocolError):
            encode_message(nested)
        with self.assertRaises(ProtocolError):
            decode_message(('{"n":' + str(2**80) + "}").encode())
        deeply_nested = b'{"n":' + b"[" * 1500 + b"0" + b"]" * 1500 + b"}"
        with self.assertRaises(ProtocolError):
            decode_message(deeply_nested)

    def test_frame_size_is_bounded_before_payload_read(self) -> None:
        left, right = socket.socketpair()
        try:
            left.sendall(struct.pack("!I", MAX_FRAME_BYTES + 1))
            with self.assertRaises(FrameTooLarge):
                receive_message(right)
        finally:
            left.close()
            right.close()

    def test_truncated_frame_and_clean_eof_are_reported(self) -> None:
        for payload in (b"", struct.pack("!I", 5) + b"{}"):
            left, right = socket.socketpair()
            try:
                if payload:
                    left.sendall(payload)
                left.shutdown(socket.SHUT_WR)
                with self.assertRaises(ConnectionClosed):
                    receive_message(right)
            finally:
                left.close()
                right.close()

    def test_real_socket_round_trip_and_read_timeout(self) -> None:
        left, right = socket.socketpair()
        try:
            send_message(left, {"type": "disconnect"})
            self.assertEqual(receive_message(right, timeout=1.0), {"type": "disconnect"})
            with self.assertRaises(socket.timeout):
                receive_message(right, timeout=0.05)
        finally:
            left.close()
            right.close()

    def test_outgoing_frame_limit_is_enforced(self) -> None:
        with self.assertRaises(FrameTooLarge):
            encode_message({"data": "x" * 2000}, max_size=1024)


class ClientSchemaTests(unittest.TestCase):
    def input_message(self) -> dict:
        return {
            "type": "input",
            "seq": 1,
            "move": [0.0, 0.0],
            "yaw": 0.0,
            "actions": [],
        }

    def test_valid_join_input_and_action_constructors(self) -> None:
        token = "A" * 43
        self.assertEqual(validate_client_message({"type": "join", "protocol": 1, "player": "alice_2", "token": token})["player"], "alice_2")
        message = self.input_message()
        message["actions"] = [break_action((1, 2, 3)), place_action((2, 2, 3), 0)]
        self.assertEqual(validate_client_message(message), message)

    def test_client_positions_inventory_and_block_names_are_not_accepted(self) -> None:
        cheats = (
            {"position": [1000.0, 1000.0, 1000.0]},
            {"inventory": ["stone"]},
            {"selected_block": "stone"},
            {"block": "stone"},
        )
        for cheat in cheats:
            message = self.input_message()
            message.update(cheat)
            with self.subTest(cheat=cheat), self.assertRaises(ProtocolError):
                validate_client_message(message)
        message = self.input_message()
        message["actions"] = [{"action": "place", "target": [1, 1, 1], "slot": 0, "block": "bedrock"}]
        with self.assertRaises(ProtocolError):
            validate_client_message(message)

    def test_movement_values_and_sequences_are_strict(self) -> None:
        invalid = (
            {"seq": 0}, {"seq": True}, {"seq": -1},
            {"move": [2.0, 0.0]}, {"move": [math.nan, 0.0]},
            {"move": [0.0]}, {"move": [True, 0.0]},
            {"yaw": math.inf},
        )
        for changes in invalid:
            message = self.input_message()
            message.update(changes)
            with self.subTest(changes=changes), self.assertRaises(ProtocolError):
                validate_client_message(message)

    def test_actions_are_bounded_and_fully_validated(self) -> None:
        message = self.input_message()
        message["actions"] = [break_action((0, 0, 0))] * 5
        with self.assertRaises(ProtocolError):
            validate_client_message(message)
        for action in (
            {"action": "place", "target": [0, 0, 0]},
            {"action": "place", "target": [0, 0, 0], "slot": -1},
            {"action": "place", "target": [0, 0, 0], "slot": True},
            {"action": "set_block", "target": [0, 0, 0]},
            {"action": "break", "target": [0.5, 0, 0]},
        ):
            message = self.input_message()
            message["actions"] = [action]
            with self.subTest(action=action), self.assertRaises(ProtocolError):
                validate_client_message(message)

    def test_unknown_type_and_join_protocol_mismatch_are_rejected(self) -> None:
        with self.assertRaises(ProtocolError):
            validate_client_message({"type": "admin", "position": [0, 0, 0]})
        with self.assertRaises(ProtocolError):
            validate_client_message({"type": "join", "protocol": True, "player": "alice", "token": "A" * 43})
        with self.assertRaises(ProtocolError):
            validate_client_message({"type": "join", "protocol": 2, "player": "alice", "token": "A" * 43})


class ServerSchemaAndChunkTests(unittest.TestCase):
    def test_chunk_runs_must_exactly_fill_volume(self) -> None:
        message = {
            "type": "chunk_snapshot", "chunk": [0, 0, 0], "revision": 0,
            "world_revision": 0, "size": 2, "palette": ["air"], "runs": [[0, 7]],
        }
        with self.assertRaises(ProtocolError):
            validate_server_message(message)
        message["runs"] = [[0, 8]]
        self.assertEqual(validate_server_message(message), message)
        message["runs"] = [[1, 8]]
        with self.assertRaises(ProtocolError):
            validate_server_message(message)

    def test_remote_snapshot_rejects_duplicate_players_and_bad_numbers(self) -> None:
        player = {"id": "alice", "position": [0.0, 1.0, 0.0], "yaw": 0.0, "last_seq": 0}
        message = {"type": "players", "tick": 1, "players": [player, player]}
        with self.assertRaises(ProtocolError):
            validate_server_message(message)
        message["players"] = [{**player, "position": [math.inf, 0.0, 0.0]}]
        with self.assertRaises(ProtocolError):
            validate_server_message(message)

    def test_revisioned_chunk_round_trip_and_block_delta(self) -> None:
        adapter = MemoryWorld(WorldBounds((-2, 0, -2), (2, 4, 2)), spawn=(0.0, 1.0, 0.0))
        world = AuthoritativeWorld(adapter, chunk_size=4)
        snapshot = world.snapshot((0, 0, 0))
        validate_server_message(snapshot.as_message())
        self.assertEqual(len(snapshot.decode_blocks()), 64)
        change = world.set_block((1, 1, 1), "stone")
        self.assertIsNotNone(change)
        validate_server_message(change.as_message())
        updated = world.snapshot((0, 0, 0))
        self.assertEqual(updated.revision, 1)
        self.assertEqual(updated.world_revision, 1)
        index = block_index((1, 1, 1), (0, 0, 0), 4)
        self.assertEqual(updated.decode_blocks()[index], "stone")
        self.assertEqual(position_for_index(index, (0, 0, 0), 4), (1, 1, 1))
        self.assertIsNone(world.set_block((1, 1, 1), "stone"))
        self.assertEqual(world.revision, 1)

    def test_negative_chunk_mapping_uses_floor_division(self) -> None:
        adapter = MemoryWorld(WorldBounds((-4, 0, -4), (4, 4, 4)), ground=False)
        world = AuthoritativeWorld(adapter, chunk_size=4)
        change = world.set_block((-1, 0, -1), "stone")
        self.assertEqual(change.chunk, (-1, 0, -1))
        snapshot = world.snapshot((-1, 0, -1))
        index = block_index((-1, 0, -1), (-1, 0, -1), 4)
        self.assertEqual(snapshot.decode_blocks()[index], "stone")


class ImportIsolationTests(unittest.TestCase):
    def test_importing_core_does_not_import_window_audio_or_image_modules(self) -> None:
        code = """
import sys
import game.multiplayer
forbidden = [name for name in sys.modules if name.split('.')[0] in {
    'pyglet', 'PIL', 'pyaudio', 'sounddevice', 'simpleaudio'
}]
assert not forbidden, forbidden
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
