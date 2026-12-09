# Multiplayer core

`game.multiplayer` is a scene-independent, authoritative TCP/TLS multiplayer core. It provides a real client/server transport, a small creative-mode movement and block-editing simulation, initial chunk replication, block deltas, and remote-player snapshots. It does **not** import pyglet, rendering, audio, image, `Scene`, or the game's main module.

The only non-standard-library dependency is `cryptography`, used for P-256 key/certificate operations. sockets, TLS, JSON, framing, hashing, tokens, threading, queues, and tests otherwise use the Python standard library. There is no pickle or object-deserialization mechanism.

## Start and join

```python
from game.multiplayer import (
    InviteStore,
    MemoryWorld,
    MultiplayerClient,
    ServerIdentity,
    start_server,
)

identity = ServerIdentity.load_or_generate("saves/multiplayer-identity")
credentials = InviteStore("saves/multiplayer-identity/multiplayer-invites.json")
alice_token = credentials.issue("alice")       # plaintext is returned once

server = start_server(
    MemoryWorld(),
    identity,
    credentials,
    host="127.0.0.1",
    port=0,                                  # ask the OS for a free port
)
host, port = server.address
print("SHA256 pin:", server.fingerprint)

client = MultiplayerClient().join(
    host,
    port,
    "alice",
    alice_token,
    server.fingerprint,                       # authenticate this out of band
)

client.send_input(move=(1.0, 0.0), yaw=0.0)  # forward, strafe
client.wait_for(lambda current: current.state.tick >= 2)

client.close()
server.stop()
```

`join_server(...)` is the convenience equivalent of constructing a client and calling `join`. `start_server(...)` similarly constructs and starts a `MultiplayerServer`. The server and client also provide context-manager cleanup. A client instance is single-use; construct a new instance to rejoin.

In a real UI, display the fingerprint and deliver it and the invite through an authenticated channel. A fingerprint learned from the same unauthenticated connection as the invite provides no meaningful man-in-the-middle protection. Binding is loopback by default. Binding a non-loopback interface is an explicit deployment decision and does not configure NAT, firewall rules, or internet discovery.

### Input and replicated state

Only these client inputs exist:

- `move=(forward, strafe)`: components in `[-1, 1]`; diagonal input is normalized.
- `yaw`: degrees, used by server movement math.
- `actions`: at most four entries created by `break_action((x, y, z))` and `place_action((x, y, z), slot)`.
- `seq`: a strictly increasing integer. Normally the client allocates it automatically.

A placement slot indexes the **server's** `creative_palette`; it is not a block name or inventory. `send_input` has no position, velocity, block-name, or inventory parameter.

Useful client APIs:

- `client.state.ready`, `.connected`, `.tick`, `.world_revision`, `.last_error`
- `client.state.get_block(position)`
- `client.state.get_chunk(chunk_position)` (returns a defensive copy)
- `client.state.remote_players()` (excludes the local player)
- `client.state.snapshot()` (defensive scene-neutral state summary)
- `client.drain_events()` for bounded `snapshot_complete`, `block_delta`, `input_ack`, and `error` events
- `client.wait_for(predicate, timeout=...)` for state integration without renderer dependencies

An `input_ack` contains one result per action. Rejection reasons include `out_of_bounds`, `out_of_reach`, `unbreakable`, `nothing_to_break`, `occupied`, `invalid_slot`, and `intersects_player`.

## World adapter integration

Implement `WorldAdapter` to connect an existing world without inheriting scene or renderer types:

```python
class GameWorldAdapter(WorldAdapter):
    bounds = WorldBounds((-128, 0, -128), (128, 64, 128))
    spawn = (0.5, 1.0, 0.5)

    def get_block(self, position):
        ...  # return a server-side internal block identifier

    def set_block(self, position, block):
        ...  # apply a trusted authoritative mutation

    # Optional overrides:
    # is_solid(block), is_replaceable(block), is_breakable(block)
```

The adapter contract is:

- `bounds` is a `WorldBounds(minimum, maximum)`; maximum coordinates are exclusive.
- `spawn` is a valid, non-colliding server spawn `(x, y, z)`.
- `get_block` and `set_block` use integer block coordinates and trusted internal block names.
- Adapter methods must be safe on server/network threads. `AuthoritativeWorld` serializes its own calls, but a scene that also accesses the adapter may need its own synchronization or main-thread queue.
- `is_solid`, `is_replaceable`, and `is_breakable` define collision, placement, and protection semantics. Bedrock is unbreakable by default.

Use `server.set_block(position, block)` for trusted game/script mutations so global and per-chunk revisions advance and connected clients receive deltas. Direct adapter writes do not create revisions and are not replicated. The adapter must not be exposed to network message handlers as a generic client-selected `set_block` API.

`MemoryWorld` is a thread-safe flat-world implementation for standalone use and tests. `AuthoritativeWorld` can also wrap an adapter explicitly. Its `snapshot(chunk_position)` and revision API are scene-neutral.

## Wire protocol

Every frame is:

1. an unsigned four-byte big-endian payload length; and
2. exactly one UTF-8 JSON object of at most 256 KiB by default.

JSON rejects duplicate keys, non-finite numbers, malformed UTF-8, trailing values, excessive nesting, oversized integers, and unknown message fields. There are no language-object tags or deserialization callbacks. Endpoint schemas are allowlisted.

The connection flow is deliberately ordered:

1. TCP connection and TLS handshake, with TLS 1.2 as the minimum.
2. The client hashes the peer's exact DER certificate with SHA256 and constant-time compares it to the trusted pin.
3. **Only after the pin matches**, the client sends `join` with the protocol version, player name, and invite token.
4. The server validates the invite, player availability, and connection limits.
5. The server sends `welcome`, RLE `chunk_snapshot` messages, and `snapshot_complete` at one locked revision boundary.
6. The client sends `input`; the server sends `input_ack`, `block_delta`, and 20 Hz `players` snapshots.

Chunks use x-fastest, then z, then y ordering. A snapshot contains a palette and `[palette_index, run_length]` pairs covering exactly `size ** 3` cells. Deltas carry both a global world revision and a per-chunk revision. Out-of-bounds cells in an edge snapshot are represented as immutable bedrock. The initial chunk radius is configurable from 0 through 4 around spawn and clipped to world bounds.

## Authority model

The server owns player positions and the world. It never accepts a client position, client-selected block identifier, or inventory state.

- Simulation runs at a fixed 20 Hz (`FIXED_DT = 0.05`). At most one queued input per player is processed per tick, so queued messages cannot multiply movement speed.
- Input sequences are strictly increasing. Movement components and yaw must be finite and bounded.
- Default horizontal speed is 4.5 blocks/second. Movement uses substeps, axis-separated solid-block collision, and world/player AABB bounds.
- Reach is measured from the authoritative eye position to the nearest point on the target block AABB (default maximum 6 blocks).
- Break checks bounds, reach, replaceability, and adapter breakability (including bedrock).
- Placement checks bounds, reach, replaceability, a server-side creative-palette slot, and intersection with every online player AABB.
- World mutation and its checks are serialized. Accepted changes increment revisions and are broadcast as deltas.

## Credentials and certificate identity

`ServerIdentity.load_or_generate(directory)` creates or loads:

- `multiplayer-key.pem`: an unencrypted P-256 private key;
- `multiplayer-cert.pem`: a matching self-signed P-256 certificate using SHA256.

Existing files are reused, preserving the installation's fingerprint. Missing pairs, mismatched keys, non-P-256 keys, and invalid self-signatures fail closed rather than silently changing identity. Private writes use mode `0600` on POSIX; Windows security depends on the directory ACL.

`InviteStore.issue(player)` returns a canonical base64url encoding of 32 cryptographically random bytes (256 bits). Only `SHA256(decoded_token)` is stored in the JSON credential file. Issue again to rotate; `revoke` removes access. Verification uses constant-time digest comparison and a generic network authentication failure. Plaintext tokens are not included in snapshots, events, or logs.

The private key is not passphrase-encrypted because the standalone server must load it unattended. Protect the identity directory and backups with OS permissions.

## Limits and timeouts

`ServerConfig` and `ClientConfig` expose bounded defaults:

| Control | Server default |
| --- | ---: |
| TLS handshake / authentication / authenticated read timeout | 5 s / 5 s / 30 s |
| Maximum frame | 256 KiB |
| Maximum players / pending handshakes | 16 / 8 |
| Pending input / outgoing messages per player | 32 / 128 |
| Input rate / burst | 40 messages/s / 80 |
| Actions per input | 4 |
| Fixed simulation rate | 20 Hz |

The client defaults to 5 s connect and handshake timeouts, a 15 s read timeout, and a 256-event bounded queue. A full server output queue disconnects a slow peer rather than growing without limit. Excess pending handshakes are closed. Protocol, sequence, rate, and queue violations are fatal to that connection. Client chunk state is capped at 1024 chunks; the server's maximum initial radius produces at most 729 chunks.

OpenSSL socket reads and writes are serialized per connection. `select` polling keeps outbound input/snapshots flowing while the peer is idle, without unsafe concurrent operations on one `SSLSocket`.

## Threat model

When the certificate pin and invite remain secret and are delivered securely, this design is intended to provide:

- TLS 1.2+ confidentiality and integrity in transit;
- server identity authentication through the exact certificate hash, even with a self-signed certificate;
- no invite disclosure to a server presenting the wrong certificate;
- high-entropy per-player credentials that are not stored in plaintext;
- resistance to position teleports, speed multiplication, replayed/reordered input, arbitrary block selection, bedrock breaking, out-of-bounds edits, excessive reach, and placement inside players;
- bounded parsing and per-connection queues/rates/players/handshakes.

It does **not** protect against:

- a compromised host/server, malicious trusted server, stolen private key, token, or fingerprint;
- a user who publishes the invite or accepts an unverified fingerprint;
- OS malware reading process memory or the unattended private key;
- exhaustive resource-exhaustion attacks, distributed DoS, bandwidth saturation, or all application-level timer side channels;
- malicious or buggy trusted `WorldAdapter` code;
- internet connectivity/NAT traversal or discovery by itself.

There is no CA/PKI fallback, password authentication, account recovery, ban system, per-IP firewall, or administrative protocol. Those should be separate, explicitly authenticated features rather than extra unchecked fields in `input`.

## Current limitations

This is a playable core, not full Minecraft survival multiplayer:

- horizontal creative movement only; no jumping, gravity, flying, swimming, health, combat, or survival inventory;
- no line-of-sight raycast, block-breaking progress, item drops, fluids, lighting, or entity physics beyond solid collision;
- initial snapshots and subsequent deltas only; no client chunk-request/streaming or unload protocol;
- no client prediction/interpolation, lag compensation, persistence of online sessions, or reconnect state restoration;
- no renderer/`Scene` wiring yet—the integration APIs above are intentionally scene-independent;
- no external-network test traffic. Tests use temporary directories, localhost, and port 0 only.

## Tests

The `tests/test_multiplayer_*.py` unittest modules cover strict JSON/framing, schemas, identity/credential persistence, pin mismatch ordering, authority cheats, sequence/rate/queue/player bounds, revisions, real TLS loopback, and handshake/auth/read timeouts. The core import isolation test also checks that no window, audio, or image modules are loaded.

For the project's zero-window/silent-audio run, configure pyglet before loading the tests, then run these modules with `unittest`:

- `tests.test_multiplayer_protocol`
- `tests.test_multiplayer_security`
- `tests.test_multiplayer_authority`
- `tests.test_multiplayer_transport`

No display, audio device, or external network is needed. `cryptography` must be available to the test interpreter; if it is absent, install it in a project-local virtual environment rather than changing the global environment.
