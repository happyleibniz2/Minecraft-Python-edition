# Envelope — local mail adaptation

A playable, local-only adaptation of **Envelope 0.8.2** for Minecraft Python
Edition. It adds letters, packages, address tags, uniquely addressed mailboxes,
and a pigeon courier without opening a custom GUI.

## Attribution and license

Original Envelope mod: **mortuusars and ceit.wonders**.

- Source: <https://github.com/mortuusars/Envelope>
- Mod page: <https://www.curseforge.com/minecraft/mc-mods/envelope>
- Adapted source snapshot: `mods_origin/envelope-fabric-1.21.1-0.8.2`

The original item, mailbox, and pigeon textures in `assets/` are copied from
that snapshot and are used unmodified in normal interactive mode. Envelope is
licensed under **GNU General Public License v3 (GPLv3)**. This adaptation is
also distributed under GPLv3; see `LICENSE`. No endorsement by the original
authors is implied.

## Items

Registered ids are prefixed because the host has one global item registry:

- `envelope_letter_and_quill`
- `envelope_letter` and `envelope_sealed_letter`
- `envelope_package` and `envelope_sealed_package`
- `envelope_address_tag`
- `envelope_mailbox`
- `envelope_pigeon` plus `envelope_pigeon_spawn_egg`

Native stack metadata is the optional third dictionary in
`[name, count, metadata]`. Letter text, addressee, package contents, and mail
status live there. Package payloads and inbox transfers deep-copy the complete
stack so counts and all metadata survive round trips.

## Crafting and controls

Engine-native 2×2 recipes are: book-and-quill + feather → letter-and-quill;
two oak planks → two address tags; three oak planks → one package; and three oak
planks + iron ore → one mailbox.

All actions use ordinary **right-click**:

| Held item / target | Action |
| --- | --- |
| Mailbox item / block face | Place a mailbox. Its first owner gets a unique address and default mailbox. |
| Blank address tag / mailbox | Bind the tag to that mailbox and make it your default. |
| Addressed tag / mailbox | Claim that unique address for the mailbox, bind the tag, and make it your default. An address owned by another mailbox is rejected. |
| Addressed tag / elsewhere | Select it as the current compose target. A blank tag copies the current target/default. |
| Letter and quill / anywhere | Fold a sealed letter to the current target. An addressed tag in the next hotbar slot overrides the default; a clicked mailbox is another convenient target. |
| Package / anywhere | Pack up to **16** items from the next hotbar slot (slot 8 wraps to slot 0), then seal for the current target. |
| Sealed package / anywhere | Unpack an unmailed package. Delivered or returned packages can also be unpacked; in-transit cargo cannot. |
| Sealed letter or package / mailbox | Send one item by pigeon. The clicked mailbox is the return address. |
| Empty hand / mailbox | Retrieve as many inbox stacks as fit into empty inventory slots. Unretrieved mail stays safely in the inbox. |
| Sealed letter / anywhere | Open an unmailed, delivered, or returned letter and show its text. |
| Open letter / anywhere | Show its text again. |

Delivery time is `max(1 second, Euclidean distance / 12 blocks per second)` for
each leg. After the outbound leg, the pigeon returns to the sender. On success
it returns empty; unknown/removed recipients and full inboxes send the exact
mail back. If the return mailbox is gone or full, the sender's current default
is tried. If neither can accept the item, the courier keeps it in a persisted
waiting delivery and retries—cargo is never silently deleted.

Mailbox address, owner, and inbox state are stored under the `envelope` key in
`scene.cubes.block_states[position]`, so ordinary world block-state persistence
includes them. `world_save` additionally stores player defaults/targets and all
active delivery routes, remaining times, and cargo. `world_load` restores routes
without requiring rendered entities; visible pigeons are recreated on ticking.

## Public compose/integration API

`runtime.py` has no pyglet or game imports. Useful pure functions are:

```python
sealed = compose_letter(quill_stack, "Editable message", "friend", "alice")
package = pack_package(package_stack, payload_stack, "friend", "alice")
payload = unpack_package(package)
```

These functions return new stacks and do not mutate their inputs. The scene
runtime is available through `get_runtime(scene)`. `MailRuntime.compose`,
`pack`, `send_mail`, `retrieve_inbox`, `set_default_address`, and
`set_compose_target` expose the same operations as the controls. `mod.py` also
exports `set_default_address(scene, player, address)` and
`set_compose_target(scene, player, address)`.

## Limitations

- Local single-world mail only; there are no server packets or cross-world
  addresses.
- No custom compose/inventory GUI, audio, original Java recipes, seal dyes,
  payback service, pigeonholes, charred pigeons, or service addresses.
- Text is supplied by the public compose API or existing stack metadata; normal
  right-click folds the current/blank draft rather than opening a text editor.
- One package holds one bounded stack (16 items) and cannot nest packages or
  mailboxes. Inboxes hold 16 mail stacks.
- Visible courier flight is a straight line and does not pathfind. Logical
  delivery continues if entity rendering/spawning is unavailable.
- Strict headless mode registers the pure entity factory, logical spawn-egg
  mapping, and event runtime. Item/block icons are skipped there; no texture or
  sound is loaded.
