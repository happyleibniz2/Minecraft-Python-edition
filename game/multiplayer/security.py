"""Certificate identities and opaque per-player invite credentials.

Only the standard library and ``cryptography`` are used.  Invite tokens are
256-bit random values; their plaintext is returned once and never persisted.
"""

from __future__ import annotations

import base64
import binascii
import datetime as _datetime
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import ssl
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .protocol import ProtocolError, validate_invite_token, validate_player_name

CERTIFICATE_FILE = "multiplayer-cert.pem"
PRIVATE_KEY_FILE = "multiplayer-key.pem"
CREDENTIALS_FILE = "multiplayer-invites.json"
_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_DUMMY_DIGEST = hashlib.sha256(b"not-a-valid-invite-token").digest()


class SecurityError(ValueError):
    """Invalid or inconsistent local security material."""


class CertificatePinMismatch(SecurityError):
    """The connected TLS peer did not present the pinned certificate."""


class AuthenticationError(SecurityError):
    """The server rejected the player or invite token."""


def normalize_fingerprint(fingerprint: str) -> str:
    """Normalize hexadecimal SHA256 fingerprints, accepting colon separators."""
    if not isinstance(fingerprint, str):
        raise SecurityError("certificate fingerprint must be text")
    normalized = fingerprint.replace(":", "").replace(" ", "").lower()
    if not _FINGERPRINT_RE.fullmatch(normalized):
        raise SecurityError("expected a SHA256 certificate fingerprint (32 bytes)")
    return normalized


def certificate_fingerprint(der_certificate: bytes) -> str:
    if not isinstance(der_certificate, bytes) or not der_certificate:
        raise SecurityError("peer did not provide a DER certificate")
    return hashlib.sha256(der_certificate).hexdigest()


def _atomic_write(path: Path, data: bytes, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temporary = Path(temporary_name)
    try:
        if private and os.name != "nt":
            os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        if private and os.name != "nt":
            path.chmod(0o600)
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        temporary.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class ServerIdentity:
    """A per-install P-256 private key, self-signed certificate and pin."""

    certificate_path: Path
    private_key_path: Path
    certificate_der: bytes
    fingerprint: str

    @classmethod
    def load_or_generate(cls, directory: str | os.PathLike[str]) -> "ServerIdentity":
        directory_path = Path(directory)
        certificate_path = directory_path / CERTIFICATE_FILE
        private_key_path = directory_path / PRIVATE_KEY_FILE
        if certificate_path.exists() != private_key_path.exists():
            raise SecurityError("certificate and private key must both exist")
        if certificate_path.exists():
            return cls.load(certificate_path, private_key_path)
        return cls.generate(directory_path)

    @classmethod
    def generate(cls, directory: str | os.PathLike[str]) -> "ServerIdentity":
        directory_path = Path(directory)
        directory_path.mkdir(parents=True, exist_ok=True)
        private_key = ec.generate_private_key(ec.SECP256R1())
        subject = issuer = x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "Minecraft Python multiplayer host")]
        )
        now = _datetime.datetime.now(_datetime.timezone.utc)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(private_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - _datetime.timedelta(minutes=5))
            .not_valid_after(now + _datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.DNSName("localhost"),
                        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                        x509.IPAddress(ipaddress.IPv6Address("::1")),
                    ]
                ),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    key_encipherment=False,
                    content_commitment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(private_key, hashes.SHA256())
        )
        certificate_pem = certificate.public_bytes(serialization.Encoding.PEM)
        key_pem = private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        certificate_path = directory_path / CERTIFICATE_FILE
        private_key_path = directory_path / PRIVATE_KEY_FILE
        _atomic_write(private_key_path, key_pem, private=True)
        try:
            _atomic_write(certificate_path, certificate_pem)
        except BaseException:
            private_key_path.unlink(missing_ok=True)
            raise
        return cls.load(certificate_path, private_key_path)

    @classmethod
    def load(
        cls,
        certificate_path: str | os.PathLike[str],
        private_key_path: str | os.PathLike[str],
    ) -> "ServerIdentity":
        certificate_file = Path(certificate_path)
        key_file = Path(private_key_path)
        try:
            certificate = x509.load_pem_x509_certificate(certificate_file.read_bytes())
            private_key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
        except (OSError, ValueError) as exc:
            raise SecurityError("cannot load multiplayer certificate identity") from exc
        if not isinstance(private_key, ec.EllipticCurvePrivateKey):
            raise SecurityError("multiplayer private key must be elliptic curve")
        if not isinstance(private_key.curve, ec.SECP256R1):
            raise SecurityError("multiplayer private key must use P-256")
        public_key = certificate.public_key()
        if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(public_key.curve, ec.SECP256R1):
            raise SecurityError("multiplayer certificate must contain a P-256 public key")
        if private_key.public_key().public_numbers() != public_key.public_numbers():
            raise SecurityError("certificate and private key do not match")
        if certificate.issuer != certificate.subject:
            raise SecurityError("multiplayer certificate must be self-signed")
        try:
            public_key.verify(
                certificate.signature,
                certificate.tbs_certificate_bytes,
                ec.ECDSA(certificate.signature_hash_algorithm),
            )
        except (InvalidSignature, ValueError) as exc:
            raise SecurityError("multiplayer certificate self-signature is invalid") from exc
        der = certificate.public_bytes(serialization.Encoding.DER)
        return cls(certificate_file, key_file, der, certificate_fingerprint(der))

    def server_context(self) -> ssl.SSLContext:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.options |= ssl.OP_NO_COMPRESSION
        if hasattr(ssl, "OP_NO_RENEGOTIATION"):
            context.options |= ssl.OP_NO_RENEGOTIATION
        context.load_cert_chain(str(self.certificate_path), str(self.private_key_path))
        return context


def client_tls_context() -> ssl.SSLContext:
    """Create a TLS 1.2+ context intended for explicit certificate pinning.

    CA and hostname checks are disabled because a per-install self-signed
    certificate has no public CA chain.  The caller MUST compare the SHA256
    fingerprint of the DER certificate before transmitting credentials; the
    provided client implementation always does so.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.options |= ssl.OP_NO_COMPRESSION
    if hasattr(ssl, "OP_NO_RENEGOTIATION"):
        context.options |= ssl.OP_NO_RENEGOTIATION
    return context


class InviteStore:
    """JSON-backed per-player invite hashes with constant-time verification."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._lock = RLock()
        self._hashes: dict[str, bytes] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or set(raw) != {"version", "players"} or raw["version"] != 1:
                raise SecurityError("unsupported invite store")
            players = raw["players"]
            if not isinstance(players, dict):
                raise SecurityError("invalid invite store players")
            loaded: dict[str, bytes] = {}
            for player, record in players.items():
                validate_player_name(player)
                if not isinstance(record, dict) or set(record) != {"sha256"}:
                    raise SecurityError("invalid invite record")
                digest_hex = record["sha256"]
                if not isinstance(digest_hex, str) or not re.fullmatch(r"[0-9a-f]{64}", digest_hex):
                    raise SecurityError("invalid invite digest")
                loaded[player] = bytes.fromhex(digest_hex)
            self._hashes = loaded
        except (OSError, UnicodeError, json.JSONDecodeError, ProtocolError) as exc:
            raise SecurityError("cannot load invite store") from exc

    def _save(self) -> None:
        raw = {
            "version": 1,
            "players": {
                player: {"sha256": digest.hex()}
                for player, digest in sorted(self._hashes.items())
            },
        }
        data = json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
        _atomic_write(self.path, data, private=True)

    @staticmethod
    def decode_token(token: str) -> bytes:
        validate_invite_token(token)
        try:
            decoded = base64.b64decode(token + "=", altchars=b"-_", validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProtocolError("invalid invite token encoding", "invalid_token") from exc
        if len(decoded) != 32:
            raise ProtocolError("invite tokens must contain 256 bits", "invalid_token")
        canonical = base64.urlsafe_b64encode(decoded).rstrip(b"=").decode("ascii")
        if not hmac.compare_digest(canonical, token):
            raise ProtocolError("invite token is not canonical base64url", "invalid_token")
        return decoded

    @staticmethod
    def _digest(token: str) -> bytes:
        return hashlib.sha256(InviteStore.decode_token(token)).digest()

    def issue(self, player: str) -> str:
        """Create or rotate a player's token; only its SHA256 digest is saved."""
        validate_player_name(player)
        token = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
        digest = self._digest(token)
        with self._lock:
            self._hashes[player] = digest
            self._save()
        return token

    def verify(self, player: str, token: str) -> bool:
        """Verify without revealing whether the player or token was wrong."""
        try:
            validate_player_name(player)
            candidate = self._digest(token)
        except (ProtocolError, ValueError, TypeError):
            candidate = secrets.token_bytes(32)
        with self._lock:
            expected = self._hashes.get(player, _DUMMY_DIGEST)
            return hmac.compare_digest(expected, candidate)

    def revoke(self, player: str) -> None:
        validate_player_name(player)
        with self._lock:
            self._hashes.pop(player, None)
            self._save()

    def players(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._hashes))
