"""Real localhost TLS loopback, pinning, replication and timeout tests."""

from __future__ import annotations

import socket
import time

from game.multiplayer import (
    AuthenticationError,
    CertificatePinMismatch,
    MultiplayerClient,
    ServerConfig,
    ServerIdentity,
    break_action,
    place_action,
    receive_message,
)
from game.multiplayer.security import InviteStore, client_tls_context
from tests.test_multiplayer_helpers import MultiplayerHarness


class TLSLoopbackTests(MultiplayerHarness):
    def test_real_tls_join_loads_chunks_and_remote_player_snapshots(self) -> None:
        server = self.start_server()
        self.assertEqual(server.address[0], "127.0.0.1")
        self.assertNotEqual(server.address[1], 0)
        alice = self.client("alice")
        self.assertTrue(alice.state.ready)
        self.assertTrue(alice.connected)
        self.assertIn(alice.tls_version, {"TLSv1.2", "TLSv1.3"})
        self.assertEqual(alice.state.chunk_size, 16)
        self.assertEqual(len(alice.state.chunks), 1)
        self.assertEqual(alice.state.spawn, (0.5, 1.0, 0.5))
        self.assertEqual(alice.state.get_block((0, 0, 0)), "bedrock")
        bob = self.client("bob")
        self.assertTrue(bob.state.ready)
        self.assertTrue(alice.wait_for(lambda client: "bob" in client.state.remote_players()))
        self.assertTrue(bob.wait_for(lambda client: "alice" in client.state.remote_players()))
        remote = alice.state.remote_players()["bob"]
        self.assertEqual(remote["position"], [0.5, 1.0, 0.5])
        self.assertGreaterEqual(alice.state.tick, 1)

    def test_block_deltas_update_chunk_and_world_revisions_on_all_clients(self) -> None:
        server = self.start_server()
        alice = self.client("alice")
        bob = self.client("bob")
        alice.send_input(actions=[place_action((2, 1, 0), 0)])
        self.assertTrue(alice.wait_for(lambda client: client.state.world_revision == 1))
        self.assertTrue(bob.wait_for(lambda client: client.state.world_revision == 1))
        for client in (alice, bob):
            self.assertEqual(client.state.get_block((2, 1, 0)), "stone")
            self.assertEqual(client.state.get_chunk((0, 0, 0)).revision, 1)
        self.assertTrue(
            alice.wait_for(
                lambda client: any(
                    event["type"] == "input_ack" and event["seq"] == 1
                    for event in client.state._events
                )
            )
        )
        alice.send_input(actions=[break_action((2, 1, 0))])
        self.assertTrue(bob.wait_for(lambda client: client.state.world_revision == 2))
        self.assertEqual(bob.state.get_block((2, 1, 0)), "air")
        self.assertEqual(bob.state.get_chunk((0, 0, 0)).revision, 2)
        self.assertEqual(server.world.revision, 2)

    def test_remote_movement_is_replicated_from_server_position(self) -> None:
        self.start_server()
        alice = self.client("alice")
        bob = self.client("bob")
        self.assertTrue(bob.wait_for(lambda client: "alice" in client.state.remote_players()))
        original = bob.state.remote_players()["alice"]["position"]
        alice.send_input(move=(1.0, 0.0))
        self.assertTrue(
            bob.wait_for(
                lambda client: client.state.remote_players().get("alice", {}).get("position") != original
            )
        )
        moved = bob.state.remote_players()["alice"]["position"]
        self.assertGreater(moved[2], original[2])
        self.assertEqual(moved[0], original[0])
        self.assertEqual(moved[1], original[1])

    def test_trusted_integration_hook_replicates_without_client_block_names(self) -> None:
        server = self.start_server()
        client = self.client()
        revision = server.set_block((1, 1, 0), "stone")
        self.assertEqual(revision, 1)
        self.assertTrue(client.wait_for(lambda current: current.state.world_revision == 1))
        self.assertEqual(client.state.get_block((1, 1, 0)), "stone")

    def test_disconnect_removes_remote_player_snapshot(self) -> None:
        self.start_server()
        alice = self.client("alice")
        bob = self.client("bob")
        self.assertTrue(alice.wait_for(lambda client: "bob" in client.state.remote_players()))
        bob.close()
        self.clients.remove(bob)
        self.assertTrue(alice.wait_for(lambda client: "bob" not in client.state.remote_players()))


class CredentialPinningLoopbackTests(MultiplayerHarness):
    def test_wrong_pin_closes_before_invite_is_sent_to_server_auth(self) -> None:
        harness = self

        class CountingStore(InviteStore):
            calls = 0

            def verify(self, player: str, token: str) -> bool:
                self.calls += 1
                return super().verify(player, token)

        counting = CountingStore(self.directory / "invites.json")
        self.credentials = counting
        server = self.start_server()
        other_identity = ServerIdentity.generate(self.directory / "other")
        client = MultiplayerClient()
        with self.assertRaises(CertificatePinMismatch):
            client.join(
                *server.address,
                "alice",
                self.tokens["alice"],
                other_identity.fingerprint,
            )
        self.assertFalse(client.connected)
        self.assertEqual(client.peer_fingerprint, server.fingerprint)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline and server.players():
            time.sleep(0.01)
        self.assertEqual(counting.calls, 0, "invite reached authentication before certificate pinning")
        self.assertEqual(server.players(), [])
        self.assertNotIn(self.tokens["alice"], str(client.state.snapshot()))

    def test_correct_pin_with_wrong_token_is_rejected(self) -> None:
        server = self.start_server()
        client = MultiplayerClient()
        with self.assertRaises(AuthenticationError):
            client.join(*server.address, "alice", "A" * 43, server.fingerprint)
        self.assertFalse(client.connected)
        self.assertEqual(server.players(), [])

    def test_token_cannot_be_used_for_another_player(self) -> None:
        server = self.start_server()
        client = MultiplayerClient()
        with self.assertRaises(AuthenticationError):
            client.join(*server.address, "bob", self.tokens["alice"], server.fingerprint)
        self.assertEqual(server.players(), [])


class TimeoutLoopbackTests(MultiplayerHarness):
    def test_server_authenticated_read_timeout_disconnects_idle_peer(self) -> None:
        server = self.start_server(ServerConfig(read_timeout=0.1))
        client = self.client()
        self.assertTrue(client.wait_for(lambda current: not current.connected, timeout=2.0))
        deadline = time.monotonic() + 1.0
        while server.players() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(server.players(), [])

    def test_auth_timeout_closes_tls_peer_that_never_sends_join(self) -> None:
        server = self.start_server(ServerConfig(auth_timeout=0.1))
        raw = socket.create_connection(server.address, timeout=1.0)
        try:
            raw.settimeout(1.0)
            tls = client_tls_context().wrap_socket(raw, server_hostname=server.address[0])
            message = receive_message(tls, timeout=1.0)
            self.assertEqual(message, {"type": "error", "code": "read_timeout", "fatal": True})
            tls.close()
        finally:
            raw.close()

    def test_tls_handshake_timeout_closes_silent_tcp_connection(self) -> None:
        server = self.start_server(ServerConfig(handshake_timeout=0.1))
        raw = socket.create_connection(server.address, timeout=1.0)
        try:
            raw.settimeout(1.0)
            started = time.monotonic()
            data = raw.recv(1)
            self.assertEqual(data, b"")
            self.assertLess(time.monotonic() - started, 1.0)
        finally:
            raw.close()


if __name__ == "__main__":
    unittest.main()
