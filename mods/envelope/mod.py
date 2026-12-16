"""Eager Envelope local-mail mod entry point.

Rendering registrations are isolated here.  The mail implementation lives in
``runtime.py`` and remains importable without pyglet or any game modules.
"""

import os

try:  # Normal package import (documentation, tests, and integrations).
    from .runtime import (
        ADDRESS_TAG, LETTER, LETTER_AND_QUILL, MAILBOX, PACKAGE, PIGEON,
        SEALED_ITEMS, SEALED_LETTER, SEALED_PACKAGE, MailError, MailRuntime,
        MailService, Delivery, canonical_item, clone_stack, compose_letter, get_runtime,
        is_empty, mail_field, metadata, normalize_address, pack_package, player_key,
        set_mail_field, unpack_package,
    )
except ImportError:  # The loose-mod loader uses a non-package module name.
    from mods.envelope.runtime import (
        ADDRESS_TAG, LETTER, LETTER_AND_QUILL, MAILBOX, PACKAGE, PIGEON,
        SEALED_ITEMS, SEALED_LETTER, SEALED_PACKAGE, MailError, MailRuntime,
        MailService, Delivery, canonical_item, clone_stack, compose_letter, get_runtime,
        is_empty, mail_field, metadata, normalize_address, pack_package, player_key,
        set_mail_field, unpack_package,
    )


MOD_INFO = {
    "id": "envelope",
    "version": "0.8.2-local.1",
    "dependencies": (),
}

_VISIBLE_COURIERS = False
_ITEM_TEXTURES = {
    LETTER_AND_QUILL: ("letter_and_quill.png", 1),
    LETTER: ("letter.png", 1),
    SEALED_LETTER: ("sealed_letter.png", 1),
    PACKAGE: ("package.png", 1),
    SEALED_PACKAGE: ("sealed_package.png", 1),
    ADDRESS_TAG: ("address_tag.png", 16),
}


def _strict_headless():
    value = os.environ.get("MINECRAFT_STRICT_HEADLESS")
    if value is not None and value.lower() in ("1", "true", "yes"):
        return True
    # Importing pyglet's top-level options module does not open a window.  This
    # branch is never used to load an image; strict mode exits above.
    try:
        import pyglet
        pyglet.options["shadow_window"] = False
        return bool(pyglet.options.get("headless", False))
    except (ImportError, AttributeError):
        return False


def _pigeon_factory(scene):
    # Deliberately lazy: strict headless registers the id/factory but never
    # imports PassiveMob, OpenGL, pyglet.image, or a texture decoder.
    from mods.envelope.pigeon import Pigeon
    return Pigeon(scene)


def pre_init(api):
    """Register events and pure entity content in every mode.

    Item/block icons are skipped in strict headless mode; the core egg registry
    retains a logical mapping without image work. Normal interactive mode uses
    unmodified textures copied from Envelope 0.8.2.
    """
    global _VISIBLE_COURIERS
    headless = _strict_headless()
    _VISIBLE_COURIERS = not headless

    api.register_entity(PIGEON, _pigeon_factory)
    api.register_spawn_egg(PIGEON, 0x706862, 0xD7C59A)
    for event, callback in (
            ("item_used", item_used),
            ("client_tick", client_tick),
            ("block_added:" + MAILBOX, block_added),
            ("block_state_removed", block_removed),
            ("world_save", world_save),
            ("world_load", world_load),
            ("world_reset", world_reset)):
        api.subscribe(event, callback)

    if headless:
        return

    for name, (texture, stack_size) in _ITEM_TEXTURES.items():
        api.register_item(name, api.get_asset_path(
            "assets/textures/item/" + texture), stack_size=stack_size)

    side = api.get_asset_path("assets/textures/block/mailbox_side.png")
    roof = api.get_asset_path("assets/textures/block/mailbox_roof.png")
    base = api.get_asset_path("assets/textures/block/mailbox_base.png")
    front = api.get_asset_path("assets/textures/block/mailbox_front.png")
    api.register_block(MAILBOX, (side, side, roof, base, front, side))


def init(api):
    del api


def post_init(api):
    del api


def _runtime(scene):
    return get_runtime(scene, visible_couriers=_VISIBLE_COURIERS)


def _status(scene, text):
    gui = getattr(scene, "gui", None)
    show = getattr(gui, "showText", None)
    if callable(show):
        try:
            show(str(text))
        except Exception:
            pass


def _mailbox_at(runtime, scene, block):
    if block is None:
        return None
    try:
        position = tuple(block)
    except TypeError:
        return None
    return position if runtime.mailbox_state(scene, position) is not None else None


def _open_letter(player, slot, stack):
    opened = clone_stack(stack, 1)
    opened[0] = LETTER
    set_mail_field(opened, "opened", True)
    MailRuntime._set_slot(player, slot, stack, opened)
    return opened


def _place_mailbox(scene, player, stack, slot, placement):
    if placement is None:
        raise MailError("Aim at a block face to place the mailbox")
    runtime = _runtime(scene)
    position = tuple(placement)
    requested = mail_field(stack, "address", "") or None
    # Validate a requested address before changing the world.
    if requested:
        requested = normalize_address(requested)
        if runtime._address_owner(scene, requested, exclude=position) is not None:
            raise MailError("Address '%s' is already in use" % requested)
    cubes = getattr(scene, "cubes", None)
    add = getattr(cubes, "add", None)
    runtime.prepare_mailbox_placement(position, player, requested)
    try:
        if callable(add):
            placed = add(position, MAILBOX, now=True)
        else:
            # Tiny headless scene doubles may provide block_states only.
            runtime.on_block_added(scene, position, MAILBOX)
            placed = True
        if not placed:
            raise MailError("The mailbox cannot be placed there")
        address = runtime.bind_mailbox(scene, position, player, requested)
    finally:
        runtime.finish_mailbox_placement(position)
    MailRuntime._consume_one(player, slot, stack)
    _status(scene, "Mailbox '%s' bound to %s" % (
        address, runtime.defaults.get(player_key(player), address)))
    return True


def _bind_tag_to_mailbox(scene, player, stack, position):
    runtime = _runtime(scene)
    current = runtime.mailbox_state(scene, position)
    if current is None:
        raise MailError("This mailbox no longer exists")
    requested = normalize_address(mail_field(stack, "address", "")) or None
    address = runtime.bind_mailbox(
        scene, position, player, requested, make_default=True)
    set_mail_field(stack, "address", address)
    runtime.set_compose_target(player, address)
    _status(scene, "Address tag bound to '%s'; default mailbox updated" % address)
    return True


def _use_address_tag(scene, player, stack):
    runtime = _runtime(scene)
    address = normalize_address(mail_field(stack, "address", ""))
    if address:
        runtime.set_compose_target(player, address)
        _status(scene, "Compose target: %s" % address)
        return True
    address = runtime.compose_target(scene, player)
    if not address:
        raise MailError("Bind this tag to a mailbox first")
    set_mail_field(stack, "address", address)
    runtime.set_compose_target(player, address)
    _status(scene, "Address tag set to '%s'" % address)
    return True


def item_used(scene, player, stack, slot, block, placement, entity):
    """Handle Envelope right-clicks before ordinary item/block use.

    ``block`` is the existing clicked block position and ``placement`` is its
    adjacent placement position.  Returning True consumes every handled click;
    unrelated items and blocks retain the normal game behavior.
    """
    del entity
    if is_empty(stack):
        runtime = _runtime(scene)
        mailbox = _mailbox_at(runtime, scene, block)
        if mailbox is None:
            return False
        try:
            retrieved = runtime.retrieve_inbox(scene, player, mailbox)
        except MailError as error:
            _status(scene, str(error))
            return True
        remaining = len(runtime.mailbox_state(scene, mailbox)["inbox"])
        if retrieved:
            message = "Retrieved %d mail item%s" % (
                len(retrieved), "" if len(retrieved) == 1 else "s")
            if remaining:
                message += "; %d left (inventory full)" % remaining
            _status(scene, message)
        else:
            _status(scene, "Inbox full of items cannot be retrieved" if remaining
                    else "Mailbox inbox is empty")
        return True

    name = canonical_item(stack[0])
    runtime = _runtime(scene)
    mailbox = _mailbox_at(runtime, scene, block)

    try:
        if name == ADDRESS_TAG:
            if mailbox is not None:
                return _bind_tag_to_mailbox(scene, player, stack, mailbox)
            return _use_address_tag(scene, player, stack)

        if name in SEALED_ITEMS and mailbox is not None:
            delivery = runtime.send_mail(scene, player, stack, mailbox)
            MailRuntime._consume_one(player, slot, stack)
            seconds = delivery.duration
            _status(scene, "Pigeon sent to '%s' (%.1fs outbound)" % (
                delivery.recipient_address, seconds))
            return True

        if name == LETTER_AND_QUILL:
            sealed = runtime.compose(scene, player, stack, slot,
                                     clicked_mailbox=mailbox)
            _status(scene, "Letter sealed for '%s'" % mail_field(sealed, "recipient"))
            return True

        if name == PACKAGE:
            sealed = runtime.pack(scene, player, stack, slot,
                                  clicked_mailbox=mailbox)
            _status(scene, "Package sealed for '%s' (max %d items)" % (
                mail_field(sealed, "recipient"), 16))
            return True

        if name == SEALED_PACKAGE:
            payload = runtime.unpack(player, slot, stack)
            _status(scene, "Unpacked %d x %s" % (payload[1], payload[0]))
            return True

        if name == SEALED_LETTER:
            if mail_field(stack, "mailed", False) and not (
                    mail_field(stack, "delivered", False)
                    or mail_field(stack, "returned", False)):
                raise MailError("This letter is still in transit")
            opened = _open_letter(player, slot, stack)
            _status(scene, str(mail_field(opened, "text", "")) or "The letter is blank")
            return True

        if name == LETTER:
            _status(scene, str(mail_field(stack, "text", "")) or "The letter is blank")
            return True

        if name == MAILBOX:
            return _place_mailbox(scene, player, stack, slot, placement)
    except MailError as error:
        _status(scene, str(error))
        return True
    return False


def client_tick(scene, dt):
    _runtime(scene).tick(scene, dt)


def block_added(scene, position, block):
    try:
        return _runtime(scene).on_block_added(scene, position, block)
    except MailError as error:
        _status(scene, str(error))
        return None


def block_removed(scene, position, block, state=None):
    return _runtime(scene).on_block_removed(scene, position, block, state)


def world_save(scene):
    """Return JSON/pickle-friendly active routes and player address defaults."""
    return _runtime(scene).to_dict()


def world_load(scene, data):
    """Restore active deliveries without decoding assets or spawning entities."""
    return _runtime(scene).load(scene, data)


def world_reset(scene):
    runtime = _runtime(scene)
    runtime.reset(scene)
    # Preserve the configured normal/headless behavior across a reset.
    runtime.visible_couriers = _VISIBLE_COURIERS


def set_default_address(scene, player, address):
    """Public helper for setting a player's existing default mailbox."""
    return _runtime(scene).set_default_address(scene, player, address)


def set_compose_target(scene, player, address):
    """Public helper for setting the current address-tag compose target."""
    return _runtime(scene).set_compose_target(player, address)


def set_target(scene, player, address):
    return set_compose_target(scene, player, address)


__all__ = [
    "ADDRESS_TAG", "Delivery", "LETTER", "LETTER_AND_QUILL", "MAILBOX",
    "MOD_INFO", "MailError", "MailRuntime", "MailService", "PACKAGE", "PIGEON",
    "SEALED_LETTER", "SEALED_PACKAGE", "block_added", "block_removed",
    "client_tick", "compose_letter", "get_runtime", "init", "item_used",
    "pack_package", "post_init", "pre_init", "set_compose_target", "set_default_address",
    "set_target", "unpack_package", "world_load", "world_reset", "world_save",
]
