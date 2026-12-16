"""Pure, rendering-free local mail runtime for the Envelope adaptation.

Stacks are lists in the game's native ``[name, count, optional_metadata]``
format.  This module deliberately imports no game, pyglet, audio, or image
modules; it can therefore be tested with small ``SimpleNamespace`` scenes.
"""

from copy import deepcopy
import math
import re


MOD_ID = "envelope"
LETTER_AND_QUILL = "envelope_letter_and_quill"
LETTER = "envelope_letter"
SEALED_LETTER = "envelope_sealed_letter"
PACKAGE = "envelope_package"
SEALED_PACKAGE = "envelope_sealed_package"
ADDRESS_TAG = "envelope_address_tag"
MAILBOX = "envelope_mailbox"
PIGEON = "envelope_pigeon"

# Descriptive aliases are convenient for integrations which prefer explicit
# names, while the short constants above read naturally in the event handler.
ENVELOPE_LETTER_AND_QUILL = LETTER_AND_QUILL
ENVELOPE_LETTER = LETTER
ENVELOPE_SEALED_LETTER = SEALED_LETTER
ENVELOPE_PACKAGE = PACKAGE
ENVELOPE_SEALED_PACKAGE = SEALED_PACKAGE
ENVELOPE_ADDRESS_TAG = ADDRESS_TAG
ENVELOPE_MAILBOX = MAILBOX
ENVELOPE_PIGEON = PIGEON

MAILBOX_STATE_KEY = "envelope"
SAVE_VERSION = 1
INBOX_CAPACITY = 16
PACKAGE_CAPACITY = 16
COURIER_SPEED = 12.0  # blocks per second
MIN_TRAVEL_TIME = 1.0
RETURN_RETRY_DELAY = 4.0
MAX_LETTER_LENGTH = 4096
MAX_ADDRESS_LENGTH = 48

SEALED_ITEMS = frozenset((SEALED_LETTER, SEALED_PACKAGE))
PACKAGE_FORBIDDEN_ITEMS = frozenset((PACKAGE, SEALED_PACKAGE, MAILBOX))

# Accept ids from the Java mod in API calls as a convenience.  Registrations
# use prefixed ids because this project's item registry is global.
_ITEM_ALIASES = {
    "letter_and_quill": LETTER_AND_QUILL,
    "letter": LETTER,
    "sealed_letter": SEALED_LETTER,
    "package": PACKAGE,
    "sealed_package": SEALED_PACKAGE,
    "address_tag": ADDRESS_TAG,
    "mailbox": MAILBOX,
    "pigeon": PIGEON,
}


class MailError(ValueError):
    """A player-correctable mail operation error."""


class AddressInUse(MailError):
    """Raised when an address tag tries to claim another mailbox's address."""


def canonical_item(name):
    """Return the registered Python id for a native or Java-style item id."""
    name = str(name or "")
    if name.startswith("envelope:"):
        name = name.split(":", 1)[1]
    return _ITEM_ALIASES.get(name, name)


def normalize_address(value):
    """Normalize an address to a bounded, case-insensitive registry key."""
    value = str(value or "").strip().casefold()
    value = re.sub(r"[^a-z0-9_.-]+", "-", value).strip("-.")
    value = re.sub(r"-+", "-", value)
    return value[:MAX_ADDRESS_LENGTH].rstrip("-.")


def player_key(player):
    """Get a stable local identity without requiring a particular Player type."""
    if isinstance(player, str):
        return player.strip() or "player"
    if isinstance(player, dict):
        candidates = (player.get("uuid"), player.get("id"),
                      player.get("username"), player.get("name"))
    else:
        candidates = tuple(getattr(player, attribute, None)
                           for attribute in ("uuid", "id", "username", "name"))
    for value in candidates:
        if isinstance(value, (str, int)) and str(value).strip():
            return str(value).strip()
    return "player"


def clone_stack(stack, count=None):
    """Deep-copy a native stack, including every metadata key."""
    if not isinstance(stack, (list, tuple)) or len(stack) < 2:
        raise MailError("Invalid item stack")
    name = str(stack[0])
    try:
        amount = int(stack[1] if count is None else count)
    except (TypeError, ValueError, OverflowError) as error:
        raise MailError("Invalid item count") from error
    result = [name, amount]
    if len(stack) > 2 and stack[2] is not None:
        if not isinstance(stack[2], dict):
            raise MailError("Stack metadata must be a dictionary")
        result.append(deepcopy(stack[2]))
    return result


def is_empty(stack):
    return (not isinstance(stack, (list, tuple)) or len(stack) < 2
            or not stack[0] or not isinstance(stack[1], (int, float))
            or stack[1] <= 0)


def metadata(stack, create=False):
    """Return a stack's metadata, optionally adding the optional third item."""
    if not isinstance(stack, list) or len(stack) < 2:
        raise MailError("Invalid item stack")
    if len(stack) < 3 or stack[2] is None:
        if not create:
            return None
        if len(stack) < 3:
            stack.append({})
        else:
            stack[2] = {}
    if not isinstance(stack[2], dict):
        raise MailError("Stack metadata must be a dictionary")
    return stack[2]


def mail_field(stack, field, default=None):
    """Read a flat mail field, with read compatibility for a nested variant."""
    data = metadata(stack) or {}
    if field in data:
        return data[field]
    nested = data.get(MOD_ID)
    if isinstance(nested, dict):
        return nested.get(field, default)
    return default


def set_mail_field(stack, field, value):
    data = metadata(stack, create=True)
    data[field] = value
    nested = data.get(MOD_ID)
    if isinstance(nested, dict) and field in nested:
        nested[field] = deepcopy(value)
    return stack


def compose_letter(stack, text, recipient, sender="player"):
    """Fold one letter-and-quill stack into a new sealed-letter stack.

    This pure public compose API does not mutate ``stack``.  Integrations can
    provide arbitrary editable text and a recipient before calling the normal
    item event, or use the returned stack directly.  Unknown metadata keys are
    retained.  ``recipient`` and ``text`` are intentionally plain data so a
    future GUI does not need to change the delivery runtime.
    """
    if canonical_item(stack[0] if isinstance(stack, (list, tuple)) and stack else None) not in (
            LETTER_AND_QUILL, LETTER):
        raise MailError("A letter and quill is required")
    address = normalize_address(recipient)
    if not address:
        raise MailError("Choose a recipient address before folding the letter")
    sealed = clone_stack(stack, 1)
    sealed[0] = SEALED_LETTER
    set_mail_field(sealed, "text", str(text or "")[:MAX_LETTER_LENGTH])
    set_mail_field(sealed, "recipient", address)
    set_mail_field(sealed, "sender", str(sender or "player"))
    set_mail_field(sealed, "mailed", False)
    set_mail_field(sealed, "delivered", False)
    set_mail_field(sealed, "opened", False)
    return sealed


def pack_package(stack, contents, recipient, sender="player"):
    """Seal a bounded native stack in a package without mutating either input."""
    if canonical_item(stack[0] if isinstance(stack, (list, tuple)) and stack else None) != PACKAGE:
        raise MailError("An empty package is required")
    address = normalize_address(recipient)
    if not address:
        raise MailError("Choose a recipient address before sealing the package")
    payload = clone_stack(contents)
    if not payload[0] or payload[1] <= 0:
        raise MailError("The next hotbar slot is empty")
    if canonical_item(payload[0]) in PACKAGE_FORBIDDEN_ITEMS:
        raise MailError("Packages and mailboxes cannot be nested")
    if payload[1] > PACKAGE_CAPACITY:
        raise MailError("A package holds at most %d items" % PACKAGE_CAPACITY)
    sealed = clone_stack(stack, 1)
    sealed[0] = SEALED_PACKAGE
    set_mail_field(sealed, "contents", payload)
    set_mail_field(sealed, "recipient", address)
    set_mail_field(sealed, "sender", str(sender or "player"))
    set_mail_field(sealed, "mailed", False)
    set_mail_field(sealed, "delivered", False)
    return sealed


def unpack_package(stack):
    """Return a deep copy of a sealed package's exact payload stack."""
    if canonical_item(stack[0] if isinstance(stack, (list, tuple)) and stack else None) != SEALED_PACKAGE:
        raise MailError("A sealed package is required")
    contents = mail_field(stack, "contents")
    if not isinstance(contents, (list, tuple)):
        raise MailError("This package has no contents")
    payload = clone_stack(contents)
    if not payload[0] or not 0 < payload[1] <= PACKAGE_CAPACITY:
        raise MailError("This package has invalid contents")
    return payload


def travel_duration(start, end):
    """Seconds for one courier leg, based on Euclidean block distance."""
    start = tuple(start)
    end = tuple(end)
    distance = math.sqrt(sum((float(end[index]) - float(start[index])) ** 2
                             for index in range(3)))
    return max(MIN_TRAVEL_TIME, distance / COURIER_SPEED)


def _position(value, default=(0, 0, 0)):
    try:
        if len(value) != 3:
            raise ValueError
        return tuple(float(component) for component in value)
    except (TypeError, ValueError, OverflowError):
        return tuple(float(component) for component in default)


class Delivery:
    """Serializable outbound/return route for exactly one mail stack."""

    def __init__(self, delivery_id, mail, sender, sender_address,
                 recipient_address, origin, destination=None):
        self.delivery_id = int(delivery_id)
        self.mail = clone_stack(mail) if mail is not None else None
        self.sender = str(sender or "player")
        self.sender_address = normalize_address(sender_address)
        self.recipient_address = normalize_address(recipient_address)
        self.origin = _position(origin)
        self.destination = (_position(destination) if destination is not None else None)
        self.phase = "outbound"
        self.start = self.origin
        self.target = self.destination if self.destination is not None else self.origin
        self.duration = travel_duration(self.start, self.target)
        self.remaining = self.duration
        self.position = self.origin
        self.return_reason = ""
        self.delivered = False

    @property
    def id(self):
        return self.delivery_id

    def begin_leg(self, phase, start, target, remaining=None):
        self.phase = str(phase)
        self.start = _position(start)
        self.target = _position(target)
        self.duration = travel_duration(self.start, self.target)
        self.remaining = self.duration if remaining is None else max(0.0, float(remaining))
        self.position = self.start

    def update_position(self):
        if self.duration <= 0:
            progress = 1.0
        else:
            progress = min(1.0, max(0.0, 1.0 - self.remaining / self.duration))
        self.position = tuple(
            self.start[index] + (self.target[index] - self.start[index]) * progress
            for index in range(3)
        )
        return self.position

    def to_dict(self):
        self.update_position()
        return {
            "id": self.delivery_id,
            "mail": clone_stack(self.mail) if self.mail is not None else None,
            "sender": self.sender,
            "sender_address": self.sender_address,
            "recipient_address": self.recipient_address,
            "origin": list(self.origin),
            "destination": list(self.destination) if self.destination is not None else None,
            "phase": self.phase,
            "start": list(self.start),
            "target": list(self.target),
            "duration": float(self.duration),
            "remaining": float(self.remaining),
            "position": list(self.position),
            "return_reason": self.return_reason,
            "delivered": bool(self.delivered),
        }

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            raise MailError("Invalid saved delivery")
        mail = data.get("mail")
        delivery = cls(
            data.get("id", 0), mail, data.get("sender", "player"),
            data.get("sender_address", ""), data.get("recipient_address", ""),
            data.get("origin", (0, 0, 0)), data.get("destination"),
        )
        delivery.phase = str(data.get("phase", "outbound"))
        if delivery.phase not in ("outbound", "return", "waiting_return"):
            delivery.phase = "return" if delivery.mail is not None else "outbound"
        delivery.start = _position(data.get("start"), delivery.origin)
        delivery.target = _position(data.get("target"), delivery.start)
        try:
            delivery.duration = max(0.001, float(data.get("duration", delivery.duration)))
            delivery.remaining = min(delivery.duration, max(
                0.0, float(data.get("remaining", delivery.duration))))
        except (TypeError, ValueError, OverflowError):
            delivery.duration = travel_duration(delivery.start, delivery.target)
            delivery.remaining = delivery.duration
        delivery.return_reason = str(data.get("return_reason", "") or "")
        delivery.delivered = bool(data.get("delivered", False))
        delivery.position = _position(data.get("position"), delivery.update_position())
        return delivery


class MailRuntime:
    """Scene-independent mailbox routing, inventories, and active deliveries."""

    def __init__(self, visible_couriers=False):
        self.visible_couriers = bool(visible_couriers)
        self.defaults = {}
        self.targets = {}
        self.deliveries = []
        self.next_delivery_id = 1
        self._couriers = {}
        self._pending_mailboxes = {}

    @property
    def active_deliveries(self):
        return self.deliveries

    @property
    def default_addresses(self):
        return self.defaults

    def reset(self, scene=None):
        if scene is not None:
            for entity in list(self._couriers.values()):
                self._despawn_entity(scene, entity)
        self.defaults.clear()
        self.targets.clear()
        self.deliveries.clear()
        self._couriers.clear()
        self._pending_mailboxes.clear()
        self.next_delivery_id = 1

    # ------------------------------------------------------------- block state
    @staticmethod
    def _states(scene):
        cubes = getattr(scene, "cubes", None)
        if cubes is None:
            raise MailError("The scene has no block storage")
        states = getattr(cubes, "block_states", None)
        if not isinstance(states, dict):
            states = {}
            setattr(cubes, "block_states", states)
        return states

    @staticmethod
    def _block_name(block):
        if isinstance(block, str):
            return canonical_item(block)
        return canonical_item(getattr(block, "name", ""))

    def is_mailbox(self, scene, position):
        position = tuple(position)
        state = self._states(scene).get(position)
        if not isinstance(state, dict) or not isinstance(state.get(MAILBOX_STATE_KEY), dict):
            return False
        cubes = getattr(scene, "cubes", None)
        cube_map = getattr(cubes, "cubes", None)
        if isinstance(cube_map, dict):
            cube = cube_map.get(position)
            if cube is not None:
                return self._block_name(cube) == MAILBOX
            # Real CubeHandler also has name_at.  Its missing cube means the
            # mailbox was removed; tiny test doubles often only store states.
            if hasattr(cubes, "name_at") or cube_map:
                return False
        name_at = getattr(cubes, "name_at", None)
        if callable(name_at):
            return canonical_item(name_at(position)) == MAILBOX
        return True

    def mailbox_state(self, scene, position):
        if not self.is_mailbox(scene, position):
            return None
        state = self._states(scene)[position][MAILBOX_STATE_KEY]
        inbox = state.setdefault("inbox", [])
        if not isinstance(inbox, list):
            inbox = []
            state["inbox"] = inbox
        state["capacity"] = INBOX_CAPACITY
        return state

    def _address_owner(self, scene, address, exclude=None):
        address = normalize_address(address)
        if not address:
            return None
        for position, block_state in self._states(scene).items():
            if exclude is not None and tuple(position) == tuple(exclude):
                continue
            if not isinstance(block_state, dict):
                continue
            state = block_state.get(MAILBOX_STATE_KEY)
            if (isinstance(state, dict)
                    and normalize_address(state.get("address")) == address):
                return tuple(position)
        return None

    def unique_address(self, scene, base):
        base = normalize_address(base) or "mailbox"
        candidate = base
        suffix = 2
        while self._address_owner(scene, candidate) is not None:
            ending = "-%d" % suffix
            candidate = base[:MAX_ADDRESS_LENGTH - len(ending)].rstrip("-.") + ending
            suffix += 1
        return candidate

    def bind_mailbox(self, scene, position, player="player", address=None,
                     make_default=None):
        """Create/rebind a mailbox's state and return its unique address."""
        position = tuple(position)
        owner = player_key(player)
        states = self._states(scene)
        block_state = states.setdefault(position, {})
        state = block_state.setdefault(MAILBOX_STATE_KEY, {})
        if not isinstance(state, dict):
            state = {}
            block_state[MAILBOX_STATE_KEY] = state
        requested = normalize_address(address)
        current = normalize_address(state.get("address"))
        chosen = requested or current
        if not chosen:
            chosen = self.unique_address(scene, owner)
        occupied = self._address_owner(scene, chosen, exclude=position)
        if occupied is not None:
            raise AddressInUse("Address '%s' is already in use" % chosen)
        state["address"] = chosen
        state.setdefault("owner", owner)
        state.setdefault("inbox", [])
        if not isinstance(state["inbox"], list):
            state["inbox"] = []
        state["capacity"] = INBOX_CAPACITY
        if make_default is None:
            make_default = owner not in self.defaults
        if make_default:
            self.defaults[owner] = chosen
        return chosen

    def prepare_mailbox_placement(self, position, player, address=None):
        self._pending_mailboxes[tuple(position)] = (player_key(player), address)

    def finish_mailbox_placement(self, position):
        return self._pending_mailboxes.pop(tuple(position), (None, None))

    def on_block_added(self, scene, position, block=None):
        if self._block_name(block) != MAILBOX:
            return None
        pending_owner, pending_address = self.finish_mailbox_placement(position)
        player = pending_owner or getattr(scene, "player", "player")
        return self.bind_mailbox(scene, position, player, pending_address)

    def on_block_removed(self, scene, position, block=None, state=None):
        # The core's state-removed event includes data already detached from the
        # block table. Return stored mail as real metadata-capable dropped stacks
        # instead of silently deleting a mailbox's inbox.
        del block
        mail_state = (state or {}).get(MAILBOX_STATE_KEY, {})
        inbox = mail_state.get("inbox", ()) if isinstance(mail_state, dict) else ()
        dropped = getattr(scene, "droppedBlock", None)
        add_block = getattr(dropped, "addBlock", None)
        released = []
        for stack in list(inbox):
            try:
                stack = clone_stack(stack)
            except MailError:
                continue
            released.append(stack)
            if callable(add_block):
                add_block(
                    tuple(position), stack[0], count=stack[1],
                    metadata=stack[2] if len(stack) > 2 else None,
                    pickup_delay=0.35,
                )
        if isinstance(inbox, list):
            inbox.clear()
        # Defaults remain useful address-tag/return hints; resolution rejects
        # the removed block and active deliveries safely use their return path.
        return released

    def resolve_address(self, scene, address):
        address = normalize_address(address)
        if not address:
            return None
        for position in sorted(self._states(scene), key=repr):
            if not self.is_mailbox(scene, position):
                continue
            state = self.mailbox_state(scene, position)
            if normalize_address(state.get("address")) == address:
                return tuple(position), state
        return None

    def repair_addresses(self, scene):
        """Repair missing/duplicate saved addresses without sharing mailboxes."""
        seen = set()
        for position in sorted(list(self._states(scene)), key=repr):
            block_state = self._states(scene).get(position)
            if not isinstance(block_state, dict):
                continue
            state = block_state.get(MAILBOX_STATE_KEY)
            if not isinstance(state, dict):
                continue
            address = normalize_address(state.get("address"))
            if not address or address in seen:
                owner = normalize_address(state.get("owner")) or "mailbox"
                address = self.unique_address(scene, owner)
                # unique_address also sees this entry's old address.  A direct
                # suffix loop handles replacing a duplicate deterministically.
                suffix = 2
                candidate = address
                while candidate in seen or self._address_owner(
                        scene, candidate, exclude=position) is not None:
                    ending = "-%d" % suffix
                    candidate = owner[:MAX_ADDRESS_LENGTH - len(ending)] + ending
                    suffix += 1
                address = candidate
                state["address"] = address
            seen.add(address)
            state["capacity"] = INBOX_CAPACITY
            if not isinstance(state.get("inbox"), list):
                state["inbox"] = []

    # -------------------------------------------------------------- inventory
    @staticmethod
    def _inventory(player):
        if isinstance(player, dict):
            return player.get("inventory")
        return getattr(player, "inventory", None)

    @classmethod
    def _slots(cls, player):
        inventory = cls._inventory(player)
        if isinstance(inventory, dict):
            return inventory
        slots = getattr(inventory, "inventory", None)
        return slots if isinstance(slots, dict) else None

    @staticmethod
    def _active_slot(player):
        inventory = MailRuntime._inventory(player)
        return getattr(inventory, "activeInventory", 0)

    @staticmethod
    def _set_slot(player, slot, old_stack, new_stack):
        slots = MailRuntime._slots(player)
        if slots is None or slot is None:
            raise MailError("The player has no editable inventory slot")
        slots[slot] = new_stack
        # Event callers sometimes retain the borrowed stack for status/tooltip
        # work.  Keep that list coherent as well as replacing the mapping item.
        if isinstance(old_stack, list) and old_stack is not new_stack:
            old_stack[:] = new_stack
        return new_stack

    @classmethod
    def _consume_one(cls, player, slot, stack):
        remaining = clone_stack(stack, int(stack[1]) - 1)
        if remaining[1] <= 0:
            remaining = ["", 0]
        return cls._set_slot(player, slot, stack, remaining)

    def default_address(self, player):
        return self.defaults.get(player_key(player), "")

    def set_default_address(self, scene, player, address):
        address = normalize_address(address)
        if self.resolve_address(scene, address) is None:
            raise MailError("That default mailbox does not exist")
        self.defaults[player_key(player)] = address
        return address

    def set_compose_target(self, player, address):
        address = normalize_address(address)
        if not address:
            raise MailError("The address tag is blank")
        self.targets[player_key(player)] = address
        return address

    def compose_target(self, scene, player, stack=None, clicked_mailbox=None):
        explicit = normalize_address(mail_field(stack, "recipient", "")) if stack else ""
        if explicit:
            return explicit
        slots = self._slots(player)
        active = self._active_slot(player)
        if slots is not None:
            next_slot = (int(active) + 1) % 9
            tag = slots.get(next_slot)
            if (not is_empty(tag) and canonical_item(tag[0]) == ADDRESS_TAG):
                tagged = normalize_address(mail_field(tag, "address", ""))
                if tagged:
                    return tagged
        if clicked_mailbox is not None:
            state = self.mailbox_state(scene, clicked_mailbox)
            if state is not None and state.get("address"):
                return normalize_address(state["address"])
        key = player_key(player)
        return self.targets.get(key) or self.defaults.get(key, "")

    def compose(self, scene, player, stack, slot, text=None, recipient=None,
                clicked_mailbox=None):
        target = normalize_address(recipient) or self.compose_target(
            scene, player, stack, clicked_mailbox)
        if not target:
            raise MailError("Set a default mailbox or use an addressed tag first")
        if text is None:
            text = mail_field(stack, "text", "") or mail_field(stack, "draft", "")
        sealed = compose_letter(stack, text, target, player_key(player))
        self._set_slot(player, slot, stack, sealed)
        return sealed

    def pack(self, scene, player, stack, slot, recipient=None,
             clicked_mailbox=None):
        slots = self._slots(player)
        if slots is None:
            raise MailError("The player has no inventory")
        next_slot = (int(slot) + 1) % 9
        contents = slots.get(next_slot)
        if is_empty(contents):
            raise MailError("Put items in the next hotbar slot first")
        if canonical_item(contents[0]) in PACKAGE_FORBIDDEN_ITEMS:
            raise MailError("Packages and mailboxes cannot be nested")
        amount = min(PACKAGE_CAPACITY, int(contents[1]))
        payload = clone_stack(contents, amount)
        target = normalize_address(recipient) or self.compose_target(
            scene, player, None, clicked_mailbox)
        sealed = pack_package(stack, payload, target, player_key(player))
        # All validation is complete before either slot is changed.
        self._set_slot(player, slot, stack, sealed)
        remaining = clone_stack(contents, int(contents[1]) - amount)
        if remaining[1] <= 0:
            remaining = ["", 0]
        self._set_slot(player, next_slot, contents, remaining)
        return sealed

    def unpack(self, player, slot, stack):
        if mail_field(stack, "mailed", False) and not (
                mail_field(stack, "delivered", False)
                or mail_field(stack, "returned", False)):
            raise MailError("A package in transit cannot be unpacked")
        payload = unpack_package(stack)
        self._set_slot(player, slot, stack, payload)
        return payload

    def send_mail(self, scene, player, stack, mailbox_position):
        if canonical_item(stack[0]) not in SEALED_ITEMS:
            raise MailError("Only sealed letters and packages can be mailed")
        recipient = normalize_address(mail_field(stack, "recipient", ""))
        if not recipient:
            raise MailError("This mail has no recipient address")
        state = self.mailbox_state(scene, mailbox_position)
        if state is None:
            raise MailError("This mailbox no longer exists")
        origin = tuple(float(value) for value in mailbox_position)
        sender = str(mail_field(stack, "sender", "") or player_key(player))
        sender_address = normalize_address(state.get("address"))
        resolved = self.resolve_address(scene, recipient)
        destination = (tuple(float(value) for value in resolved[0])
                       if resolved is not None else None)
        mail = clone_stack(stack, 1)
        set_mail_field(mail, "sender", sender)
        set_mail_field(mail, "return_address", sender_address)
        set_mail_field(mail, "mailed", True)
        set_mail_field(mail, "delivered", False)
        set_mail_field(mail, "returned", False)
        delivery = Delivery(self.next_delivery_id, mail, sender, sender_address,
                            recipient, origin, destination)
        self.next_delivery_id += 1
        self.deliveries.append(delivery)
        return delivery

    # Short alias for public integrations.
    send = send_mail

    def retrieve_inbox(self, scene, player, mailbox_position):
        state = self.mailbox_state(scene, mailbox_position)
        if state is None:
            raise MailError("This mailbox no longer exists")
        inbox = state["inbox"]
        if not inbox:
            return []
        slots = self._slots(player)
        if slots is None:
            raise MailError("The player has no inventory")
        active = int(self._active_slot(player))
        inventory = self._inventory(player)
        order = [active]
        hotbar = getattr(inventory, "HOTBAR_SLOTS", range(0, 9))
        storage = getattr(inventory, "STORAGE_SLOTS", range(9, 36))
        order.extend(list(hotbar) + list(storage))
        order = list(dict.fromkeys(slot for slot in order if isinstance(slot, int)))
        empty = [slot for slot in order if is_empty(slots.get(slot))]
        retrieved = []
        while inbox and empty:
            slot = empty.pop(0)
            stack = clone_stack(inbox[0])
            slots[slot] = stack
            retrieved.append(clone_stack(stack))
            inbox.pop(0)
        return retrieved

    # --------------------------------------------------------------- delivery
    @staticmethod
    def _inbox_has_room(state):
        return len(state.get("inbox", ())) < INBOX_CAPACITY

    def _deposit_at_address(self, scene, address, mail, expected_position=None):
        resolved = self.resolve_address(scene, address)
        if resolved is None or not self._inbox_has_room(resolved[1]):
            return False
        position, state = resolved
        if expected_position is not None and tuple(position) != tuple(expected_position):
            # A rebuilt mailbox with the same address is a valid safe fallback.
            expected_position = None
        state["inbox"].append(clone_stack(mail))
        return True

    def _finish_outbound(self, scene, delivery):
        resolved = self.resolve_address(scene, delivery.recipient_address)
        if resolved is not None and self._inbox_has_room(resolved[1]):
            position, state = resolved
            mail = clone_stack(delivery.mail)
            set_mail_field(mail, "delivered", True)
            set_mail_field(mail, "delivered_to", delivery.recipient_address)
            state["inbox"].append(mail)
            delivery.mail = None
            delivery.delivered = True
            delivery.return_reason = ""
            start = tuple(float(value) for value in position)
            self._status(scene, "Mail delivered to %s" % delivery.recipient_address)
        else:
            delivery.return_reason = ("inbox full" if resolved is not None
                                      else "unknown or removed recipient mailbox")
            start = delivery.target
            self._status(scene, "Mail could not be delivered; returning to sender")
        delivery.begin_leg("return", start, delivery.origin)
        return False

    def _finish_return(self, scene, delivery):
        if delivery.mail is None:
            return True
        mail = clone_stack(delivery.mail)
        set_mail_field(mail, "returned", True)
        set_mail_field(mail, "return_reason", delivery.return_reason)
        # Prefer the actual origin.  If it was removed, the sender's current
        # default mailbox is a safe fallback.  If both are unavailable/full,
        # retain the cargo in a persisted waiting delivery instead of dropping
        # or deleting it.
        deposited = self._deposit_at_address(
            scene, delivery.sender_address, mail, delivery.origin)
        if not deposited:
            fallback = self.defaults.get(delivery.sender, "")
            if fallback and fallback != delivery.sender_address:
                deposited = self._deposit_at_address(scene, fallback, mail)
        if deposited:
            delivery.mail = None
            self._status(scene, "Mail returned to %s" % delivery.sender)
            return True
        delivery.phase = "waiting_return"
        delivery.start = delivery.position
        delivery.target = delivery.origin
        delivery.duration = RETURN_RETRY_DELAY
        delivery.remaining = RETURN_RETRY_DELAY
        return False

    def _advance_delivery(self, scene, delivery):
        if delivery.phase == "outbound":
            return self._finish_outbound(scene, delivery)
        if delivery.phase == "return":
            return self._finish_return(scene, delivery)
        # A waiting courier retries from the sender's mailbox vicinity.
        return self._finish_return(scene, delivery)

    def tick(self, scene, dt):
        try:
            dt = float(dt)
        except (TypeError, ValueError, OverflowError):
            return
        if not math.isfinite(dt) or dt <= 0:
            self._sync_couriers(scene)
            return
        completed = []
        for delivery in list(self.deliveries):
            time_left = dt
            transitions = 0
            while delivery in self.deliveries and transitions < 4:
                transitions += 1
                if delivery.remaining > time_left:
                    delivery.remaining -= time_left
                    time_left = 0.0
                    break
                time_left = max(0.0, time_left - max(0.0, delivery.remaining))
                delivery.remaining = 0.0
                delivery.position = delivery.target
                finished = self._advance_delivery(scene, delivery)
                if finished:
                    completed.append(delivery.delivery_id)
                    if delivery in self.deliveries:
                        self.deliveries.remove(delivery)
                    break
                if delivery.phase == "waiting_return" or time_left <= 0:
                    break
            delivery.update_position()
        self._sync_couriers(scene)
        for delivery_id in completed:
            self._despawn_courier(scene, delivery_id)

    # ---------------------------------------------------------- visible pigeon
    @staticmethod
    def _despawn_entity(scene, entity):
        try:
            die = getattr(entity, "die", None)
            if callable(die):
                die()
                return
            entity.is_dead = True
            entities = getattr(scene, "entity", None)
            if entities is not None and entity in entities:
                entities.remove(entity)
        except Exception:
            # Visual couriers are optional; logical mail must never depend on a
            # renderer/entity collection being available.
            return

    def _despawn_courier(self, scene, delivery_id):
        entity = self._couriers.pop(delivery_id, None)
        if entity is not None:
            self._despawn_entity(scene, entity)

    def _sync_couriers(self, scene):
        if not self.visible_couriers:
            return
        spawn = getattr(scene, "spawn_entity_by_id", None)
        active_ids = {delivery.delivery_id for delivery in self.deliveries}
        for delivery_id in set(self._couriers) - active_ids:
            self._despawn_courier(scene, delivery_id)
        for delivery in self.deliveries:
            entity = self._couriers.get(delivery.delivery_id)
            if (entity is not None and getattr(entity, "is_dead", False)):
                entity = None
                self._couriers.pop(delivery.delivery_id, None)
            if entity is None and callable(spawn):
                try:
                    position = delivery.update_position()
                    entity = spawn(PIGEON, (position[0], position[1] + 2.2,
                                            position[2]))
                    if entity is not None:
                        entity.envelope_delivery_id = delivery.delivery_id
                        entity.envelope_courier = True
                        self._couriers[delivery.delivery_id] = entity
                except Exception:
                    entity = None
            if entity is not None:
                try:
                    position = delivery.update_position()
                    entity.position = [position[0], position[1] + 2.2, position[2]]
                    entity.envelope_phase = delivery.phase
                    entity.envelope_has_mail = delivery.mail is not None
                except Exception:
                    continue

    # -------------------------------------------------------------- persistence
    def to_dict(self):
        return {
            "version": SAVE_VERSION,
            "defaults": dict(self.defaults),
            "targets": dict(self.targets),
            "next_delivery_id": int(self.next_delivery_id),
            "deliveries": [delivery.to_dict() for delivery in self.deliveries],
        }

    save = to_dict

    def load(self, scene, data):
        self.reset(scene)
        if not isinstance(data, dict):
            data = {}
        if isinstance(data.get(MOD_ID), dict) and "deliveries" not in data:
            data = data[MOD_ID]
        defaults = data.get("defaults", {})
        if isinstance(defaults, dict):
            self.defaults = {str(key): normalize_address(value)
                             for key, value in defaults.items()
                             if normalize_address(value)}
        targets = data.get("targets", {})
        if isinstance(targets, dict):
            self.targets = {str(key): normalize_address(value)
                            for key, value in targets.items()
                            if normalize_address(value)}
        saved = data.get("deliveries", ())
        if isinstance(saved, (list, tuple)):
            for entry in saved:
                try:
                    delivery = Delivery.from_dict(entry)
                except (MailError, TypeError, ValueError, OverflowError):
                    continue
                if delivery.mail is None and not delivery.delivered:
                    continue
                self.deliveries.append(delivery)
                self.next_delivery_id = max(self.next_delivery_id,
                                            delivery.delivery_id + 1)
        try:
            self.next_delivery_id = max(self.next_delivery_id,
                                        int(data.get("next_delivery_id", 1)))
        except (TypeError, ValueError, OverflowError):
            pass
        self.repair_addresses(scene)
        return self

    # ------------------------------------------------------------------ status
    @staticmethod
    def _status(scene, text):
        gui = getattr(scene, "gui", None)
        show = getattr(gui, "showText", None)
        if callable(show):
            try:
                show(str(text))
            except Exception:
                pass


def get_runtime(scene, visible_couriers=False):
    """Get the isolated runtime attached to one scene/world."""
    runtime = getattr(scene, "_envelope_mail_runtime", None)
    if not isinstance(runtime, MailRuntime):
        runtime = MailRuntime(visible_couriers=visible_couriers)
        setattr(scene, "_envelope_mail_runtime", runtime)
    return runtime


# A descriptive compatibility alias for external tests/integrations.
MailService = MailRuntime


__all__ = [
    "ADDRESS_TAG", "AddressInUse", "COURIER_SPEED", "Delivery",
    "ENVELOPE_ADDRESS_TAG", "ENVELOPE_LETTER", "ENVELOPE_LETTER_AND_QUILL",
    "ENVELOPE_MAILBOX", "ENVELOPE_PACKAGE", "ENVELOPE_PIGEON",
    "ENVELOPE_SEALED_LETTER", "ENVELOPE_SEALED_PACKAGE", "INBOX_CAPACITY",
    "LETTER", "LETTER_AND_QUILL", "MAILBOX", "MAILBOX_STATE_KEY", "MOD_ID",
    "PACKAGE", "PACKAGE_CAPACITY", "PIGEON", "SEALED_ITEMS", "SEALED_LETTER",
    "SEALED_PACKAGE", "MailError", "MailRuntime", "MailService", "canonical_item",
    "clone_stack", "compose_letter", "get_runtime", "is_empty", "mail_field",
    "metadata", "normalize_address", "pack_package", "player_key", "set_mail_field",
    "travel_duration", "unpack_package",
]
