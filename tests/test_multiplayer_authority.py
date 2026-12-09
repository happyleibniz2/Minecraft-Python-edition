"""Server-authority, anti-cheat and resource-limit tests."""

from __future__ import annotations

import math

from game.multiplayer import (
    FIXED_DT,
    TICK_RATE,
    MemoryWorld,
    MultiplayerServer,
    ProtocolError,
    ServerConfig,
    WorldBounds,
    break_action,
    place_action,
    validate_client_message,
)
from game.multiplayer.server import PlayerState, _Session
from tests.test_multiplayer_helpers import MultiplayerHarness, ServerRejected


class MovementAuthorityTests(MultiplayerHarness):
    def test_diagonal_input_cannot_exceed_fixed_tick_speed(self) -> None:
        server = self.start_server()
        client = self.raw_client()
        start = self.position()
        client.input(1, move=(1.0, 1.0))
        client.wait_ack(1)
        end = self.position()
        distance = math.dist(start, end)
        self.assertGreater(distance, 0.0)
        self.assertLessEqual(distance, server.config.movement_speed * FIXED_DT + 1e-7)
        self.assertEqual(end[1], start[1])
        self.assertEqual(TICK_RATE, 20)

    def test_solid_block_collision_is_server_checked(self) -> None:
        self.world.set_block((0, 1, 1), "stone")
        self.start_server()
        client = self.raw_client()
        start = self.position()
        client.input(1, move=(1.0, 0.0))
        client.wait_ack(1)
        end = self.position()
        self.assertGreaterEqual(end[2], start[2])
        self.assertLess(end[2], start[2] + self.server.config.movement_speed * FIXED_DT)
        self.assertLessEqual(end[2] + 0.3, 1.0 + 1e-7)

    def test_world_bounds_override_movement_input(self) -> None:
        world = MemoryWorld(
            WorldBounds((0, 0, 0), (2, 4, 2)),
            spawn=(1.5, 1.0, 1.0),
        )
        self.start_server(world=world)
        client = self.raw_client()
        start = self.position()
        client.input(1, move=(0.0, 1.0))
        client.wait_ack(1)
        end = self.position()
        self.assertGreaterEqual(end[0], start[0])
        self.assertLess(end[0], start[0] + self.server.config.movement_speed * FIXED_DT)
        self.assertLessEqual(end[0] + 0.3, 2.0 + 1e-7)

    def test_client_position_and_impossible_move_are_fatal_not_trusted(self) -> None:
        self.start_server()
        client = self.raw_client()
        start = self.position()
        message = {
            "type": "input", "seq": 1, "move": [0.0, 0.0], "yaw": 0.0,
            "actions": [], "position": [1000.0, 1000.0, 1000.0],
        }
        client.send(message)
        client.wait_error("invalid_fields")
        client.close()
        self.clients.remove(client)

        second = self.raw_client()
        self.assertEqual(self.position(), start)
        second.input(1, move=(1000.0, 0.0))
        second.wait_error("invalid_field")
        second.close()
        self.clients.remove(second)

        third = self.raw_client()
        self.assertEqual(self.position(), start)

    def test_input_sequences_are_strictly_monotonic(self) -> None:
        self.start_server()
        client = self.raw_client()
        client.input(2)
        client.input(2)
        client.wait_error("non_monotonic_sequence")

    def test_one_input_is_processed_per_player_per_fixed_tick(self) -> None:
        # Deterministic simulation check without relying on network scheduling.
        server = MultiplayerServer(self.world, self.identity, self.credentials)
        session = _Session(
            transport=None,  # type: ignore[arg-type]
            player=PlayerState("alice", list(self.world.spawn)),
            input_queue_size=8,
            output_queue_size=32,
            rate_limit=1000,
            rate_burst=1000,
        )
        session.active = True
        server._sessions["alice"] = session
        for sequence in (1, 2, 3):
            message = {
                "type": "input", "seq": sequence, "move": [1.0, 0.0],
                "yaw": 0.0, "actions": [],
            }
            validate_client_message(message)
            self.assertIsNone(session.enqueue_input(message))
        for expected_count in (1, 2, 3):
            server.tick_once()
            self.assertAlmostEqual(
                session.player.position[2],
                self.world.spawn[2] + expected_count * server.config.movement_speed * FIXED_DT,
            )
        self.assertIsNone(session.pop_input())

    def test_rate_limit_disconnects_message_floods(self) -> None:
        self.start_server(ServerConfig(input_messages_per_second=1.0, input_rate_burst=1))
        client = self.raw_client()
        client.input(1)
        client.input(2)
        client.wait_error("rate_limited")

    def test_outgoing_queue_full_disconnects_a_slow_peer(self) -> None:
        class SlowTransport:
            shutdown_called = False

            def shutdown(self, how: int) -> None:
                self.shutdown_called = True

        transport = SlowTransport()
        session = _Session(
            transport=transport,  # type: ignore[arg-type]
            player=PlayerState("alice", [0.5, 1.0, 0.5]),
            input_queue_size=1,
            output_queue_size=1,
            rate_limit=1000,
            rate_burst=1000,
        )
        self.assertTrue(session.enqueue_output({"type": "players", "tick": 1, "players": []}))
        self.assertFalse(session.enqueue_output({"type": "players", "tick": 2, "players": []}))
        self.assertTrue(session.closing.is_set())
        self.assertTrue(transport.shutdown_called)

    def test_pending_input_queue_is_bounded_and_replays_cannot_bypass_it(self) -> None:
        session = _Session(
            transport=None,  # type: ignore[arg-type]
            player=PlayerState("alice", [0.5, 1.0, 0.5]),
            input_queue_size=1,
            output_queue_size=1,
            rate_limit=1000,
            rate_burst=1000,
        )
        first = {"type": "input", "seq": 1, "move": [0, 0], "yaw": 0, "actions": []}
        second = {"type": "input", "seq": 2, "move": [0, 0], "yaw": 0, "actions": []}
        self.assertIsNone(session.enqueue_input(first))
        self.assertEqual(session.enqueue_input(second), "input_queue_full")
        self.assertEqual(session.pop_input(), first)
        self.assertIsNone(session.enqueue_input(second))
        self.assertEqual(session.enqueue_input(second), "non_monotonic_sequence")


class BlockAuthorityTests(MultiplayerHarness):
    def test_valid_break_and_palette_slot_place_create_revisions(self) -> None:
        self.world.set_block((1, 1, 0), "stone")
        server = self.start_server()
        client = self.raw_client()
        client.input(1, actions=[break_action((1, 1, 0))])
        acknowledgement = client.wait_ack(1)
        self.assertEqual(acknowledgement["actions"], [{"index": 0, "ok": True, "reason": "ok"}])
        self.assertEqual(server.world.get_block((1, 1, 0)), "air")
        self.assertEqual(server.world.revision, 1)
        client.input(2, actions=[place_action((1, 1, 0), 1)])
        acknowledgement = client.wait_ack(2)
        self.assertTrue(acknowledgement["actions"][0]["ok"])
        self.assertEqual(server.world.get_block((1, 1, 0)), "dirt")
        self.assertEqual(server.world.revision, 2)
        self.assertEqual(server.world.snapshot((0, 0, 0)).revision, 2)

    def test_bedrock_reach_bounds_and_empty_break_checks(self) -> None:
        server = self.start_server()
        client = self.raw_client()
        actions = [
            break_action((0, 0, 0)),       # bedrock
            break_action((7, 7, 7)),       # out of reach
            break_action((8, 1, 0)),       # out of bounds
            break_action((3, 1, 3)),       # air
        ]
        client.input(1, actions=actions)
        results = client.wait_ack(1)["actions"]
        self.assertEqual(
            [result["reason"] for result in results],
            ["unbreakable", "out_of_reach", "out_of_bounds", "nothing_to_break"],
        )
        self.assertTrue(all(not result["ok"] for result in results))
        self.assertEqual(server.world.revision, 0)

    def test_placement_rejects_player_intersection_occupancy_and_bad_slot(self) -> None:
        server = self.start_server()
        client = self.raw_client()
        client.input(
            1,
            actions=[
                place_action((0, 1, 0), 0),   # intersects this player's AABB
                place_action((0, 0, 0), 0),   # occupied by bedrock
                place_action((2, 1, 0), 63),  # no such server palette slot
            ],
        )
        results = client.wait_ack(1)["actions"]
        self.assertEqual(
            [result["reason"] for result in results],
            ["intersects_player", "occupied", "invalid_slot"],
        )
        self.assertEqual(server.world.revision, 0)

    def test_placement_checks_every_remote_player_not_only_requester(self) -> None:
        server = MultiplayerServer(self.world, self.identity, self.credentials)
        alice = _Session(None, PlayerState("alice", [0.5, 1.0, 0.5]), 2, 2, 100, 100)  # type: ignore[arg-type]
        bob = _Session(None, PlayerState("bob", [3.5, 1.0, 0.5]), 2, 2, 100, 100)  # type: ignore[arg-type]
        alice.active = bob.active = True
        server._sessions = {"alice": alice, "bob": bob}
        with server.world._lock:
            ok, reason = server._apply_action(alice, place_action((3, 1, 0), 0))
        self.assertFalse(ok)
        self.assertEqual(reason, "intersects_player")
        self.assertEqual(server.world.revision, 0)

    def test_server_palette_is_an_allowlist(self) -> None:
        server = self.start_server(palette=("stone",))
        client = self.raw_client()
        client.input(1, actions=[place_action((2, 1, 0), 1)])
        self.assertEqual(client.wait_ack(1)["actions"][0]["reason"], "invalid_slot")
        client.input(2, actions=[place_action((2, 1, 0), 0)])
        self.assertTrue(client.wait_ack(2)["actions"][0]["ok"])
        self.assertEqual(server.world.get_block((2, 1, 0)), "stone")

    def test_block_name_in_real_wire_action_is_rejected(self) -> None:
        server = self.start_server()
        client = self.raw_client()
        client.input(
            1,
            actions=[{"action": "place", "target": [2, 1, 0], "slot": 0, "block": "bedrock"}],
        )
        client.wait_error("invalid_fields")
        self.assertEqual(server.world.revision, 0)
        self.assertEqual(server.world.get_block((2, 1, 0)), "air")


class AdmissionLimitTests(MultiplayerHarness):
    def test_max_players_is_enforced(self) -> None:
        self.start_server(ServerConfig(max_players=1))
        self.raw_client("alice")
        with self.assertRaises(ServerRejected) as full:
            self.raw_client("bob")
        self.assertEqual(full.exception.code, "server_full")

    def test_duplicate_online_identity_is_enforced(self) -> None:
        self.start_server(ServerConfig(max_players=2))
        self.raw_client("alice")
        with self.assertRaises(ServerRejected) as duplicate:
            self.raw_client("alice")
        self.assertEqual(duplicate.exception.code, "already_online")


if __name__ == "__main__":
    unittest.main()
