"""Credential storage and per-install certificate identity tests."""

from __future__ import annotations

import hashlib
import json
import ssl
import tempfile
import unittest
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from game.multiplayer import (
    InviteStore,
    ProtocolError,
    SecurityError,
    ServerIdentity,
    normalize_fingerprint,
)
from game.multiplayer.security import (
    CERTIFICATE_FILE,
    PRIVATE_KEY_FILE,
    certificate_fingerprint,
    client_tls_context,
)


class CertificateIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_generate_load_is_stable_p256_self_signed_and_sha256_pinned(self) -> None:
        identity = ServerIdentity.load_or_generate(self.directory)
        again = ServerIdentity.load_or_generate(self.directory)
        self.assertEqual(identity.fingerprint, again.fingerprint)
        self.assertEqual(identity.certificate_der, again.certificate_der)
        self.assertRegex(identity.fingerprint, r"^[0-9a-f]{64}$")
        self.assertEqual(identity.fingerprint, hashlib.sha256(identity.certificate_der).hexdigest())
        certificate = x509.load_der_x509_certificate(identity.certificate_der)
        self.assertEqual(certificate.issuer, certificate.subject)
        self.assertIsInstance(certificate.public_key(), ec.EllipticCurvePublicKey)
        self.assertIsInstance(certificate.public_key().curve, ec.SECP256R1)
        self.assertFalse(certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        private_key = serialization.load_pem_private_key(identity.private_key_path.read_bytes(), password=None)
        self.assertIsInstance(private_key.curve, ec.SECP256R1)

    def test_separate_installations_have_different_pins(self) -> None:
        first = ServerIdentity.generate(self.directory / "first")
        second = ServerIdentity.generate(self.directory / "second")
        self.assertNotEqual(first.fingerprint, second.fingerprint)
        self.assertNotEqual(first.certificate_der, second.certificate_der)

    def test_mismatched_or_incomplete_identity_is_not_regenerated_silently(self) -> None:
        first = ServerIdentity.generate(self.directory / "first")
        second = ServerIdentity.generate(self.directory / "second")
        with self.assertRaises(SecurityError):
            ServerIdentity.load(first.certificate_path, second.private_key_path)
        second.private_key_path.unlink()
        with self.assertRaises(SecurityError):
            ServerIdentity.load_or_generate(self.directory / "second")

    def test_non_p256_key_is_rejected(self) -> None:
        identity = ServerIdentity.generate(self.directory / "identity")
        other_key = ec.generate_private_key(ec.SECP384R1())
        identity.private_key_path.write_bytes(
            other_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        with self.assertRaises(SecurityError):
            ServerIdentity.load(identity.certificate_path, identity.private_key_path)

    def test_tls_contexts_require_tls_1_2_or_newer(self) -> None:
        identity = ServerIdentity.generate(self.directory)
        server_context = identity.server_context()
        client_context = client_tls_context()
        self.assertEqual(server_context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual(client_context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertFalse(client_context.check_hostname)
        self.assertEqual(client_context.verify_mode, ssl.CERT_NONE)

    def test_fingerprint_normalization_and_der_validation(self) -> None:
        identity = ServerIdentity.generate(self.directory)
        colon_separated = ":".join(
            identity.fingerprint[index:index + 2].upper()
            for index in range(0, 64, 2)
        )
        self.assertEqual(normalize_fingerprint(colon_separated), identity.fingerprint)
        for invalid in ("", "abcd", "Z" * 64, 1234):
            with self.subTest(invalid=invalid), self.assertRaises(SecurityError):
                normalize_fingerprint(invalid)  # type: ignore[arg-type]
        with self.assertRaises(SecurityError):
            certificate_fingerprint(b"")


class InviteStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / "credentials.json"
        self.store = InviteStore(self.path)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_tokens_are_256_bit_and_only_hashes_are_persisted(self) -> None:
        token = self.store.issue("alice")
        decoded = InviteStore.decode_token(token)
        self.assertEqual(len(decoded), 32)
        self.assertEqual(len(token), 43)
        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn(token, raw)
        self.assertIn(hashlib.sha256(decoded).hexdigest(), raw)
        self.assertEqual(json.loads(raw)["version"], 1)
        self.assertTrue(self.store.verify("alice", token))
        self.assertTrue(InviteStore(self.path).verify("alice", token))

    def test_rotation_revocation_and_player_isolation(self) -> None:
        old_token = self.store.issue("alice")
        other_token = self.store.issue("bob")
        new_token = self.store.issue("alice")
        self.assertNotEqual(old_token, new_token)
        self.assertFalse(self.store.verify("alice", old_token))
        self.assertFalse(self.store.verify("alice", other_token))
        self.assertFalse(self.store.verify("bob", new_token))
        self.assertTrue(self.store.verify("alice", new_token))
        self.assertTrue(self.store.verify("bob", other_token))
        self.store.revoke("alice")
        self.assertFalse(self.store.verify("alice", new_token))
        self.assertEqual(self.store.players(), ("bob",))

    def test_unknown_and_malformed_credentials_fail_closed(self) -> None:
        token = self.store.issue("alice")
        for player, candidate in (
            ("unknown", token),
            ("alice", ""),
            ("alice", "A" * 43),
            ("alice", "not-a-token"),
            ("bad name", token),
        ):
            with self.subTest(player=player, candidate=candidate):
                self.assertFalse(self.store.verify(player, candidate))

    def test_noncanonical_base64_token_is_rejected(self) -> None:
        token = self.store.issue("alice")
        # Changing the unused trailing bits creates another base64 spelling but
        # not a token issued by this store; strict decoding also remains 32 bytes.
        replacement = "A" if token[-1] != "A" else "B"
        with self.assertRaises(ProtocolError):
            InviteStore.decode_token(token[:-1] + "=")
        self.assertFalse(self.store.verify("alice", token[:-1] + replacement))

    def test_corrupt_or_unexpected_store_json_fails_closed(self) -> None:
        self.path.write_text('{"version":1,"players":[],"plaintext":"secret"}', encoding="utf-8")
        with self.assertRaises(SecurityError):
            InviteStore(self.path)
        self.path.write_text("not json", encoding="utf-8")
        with self.assertRaises(SecurityError):
            InviteStore(self.path)
        self.path.write_text('{"version":1,"players":{"alice":{"sha256":"xyz"}}}', encoding="utf-8")
        with self.assertRaises(SecurityError):
            InviteStore(self.path)


if __name__ == "__main__":
    unittest.main()
