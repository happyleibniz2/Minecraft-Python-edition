"""Deterministic, fixed-tick redstone circuits with no rendering dependencies.

The simulator deliberately uses ordinary torches as power sources as well as
levers and buttons.  Wire and gate power is derived state; lever/button/door and
piston state is authoritative and can be persisted by the world adapter.
"""

from heapq import heappop, heappush


NEIGHBORS = (
    (1, 0, 0), (-1, 0, 0), (0, 1, 0),
    (0, -1, 0), (0, 0, 1), (0, 0, -1),
)
WIRE = "wire"
BUTTONS = frozenset(("button", "jsblock_operator_button"))
SOURCES = BUTTONS | {"torch", "lever"}
GATES = frozenset(("logic_and", "logic_or", "logic_xor", "logic_not"))
CONSUMERS = frozenset(("door", "piston", "lamp"))
NON_SOLID = frozenset((
    "water", "lava", "torch", "tall_grass", WIRE, "lever", "button",
)) | BUTTONS
TRACKED = SOURCES | GATES | CONSUMERS | frozenset((WIRE, "piston_head"))
IMMOVABLE = frozenset((
    "bedrock", "obsidian", "chest", "spawner", "door", "piston_head",
    "torch", "wire", "lever", "button", "tall_grass", "water", "lava",
)) | BUTTONS
FACING = {
    "north": (0, 0, -1),
    "south": (0, 0, 1),
    "east": (1, 0, 0),
    "west": (-1, 0, 0),
}


def add(position, offset):
    return tuple(position[index] + offset[index] for index in range(3))


def default_block_state(name):
    """Return fresh primitive state for a newly placed interactive block."""
    if name == "lever":
        return {"enabled": False}
    if name in BUTTONS:
        return {"pressed_ticks": 0}
    if name == WIRE:
        return {"power": 0}
    if name in GATES:
        return {"facing": "north", "power": 0}
    if name == "door":
        return {"facing": "north", "manual_open": False, "open": False}
    if name == "piston":
        return {"facing": "north", "extended": False}
    return {}


def is_tracked(name):
    return name in TRACKED


def is_solid(name, state=None):
    if name is None or name in NON_SOLID:
        return False
    return name != "door" or not bool((state or {}).get("open", False))


class RedstoneSimulator:
    """Evaluate circuits at a server-owned 20 Hz tick.

    Adapters provide ``name_at``, ``state_at``, ``set_redstone_state``,
    ``redstone_positions`` and ``apply_redstone_transaction``.  No recursion or
    unbounded feedback loop is used: wires relax at most fifteen levels and
    gates commit on a later tick.
    """

    BUTTON_TICKS = 20
    PISTON_LIMIT = 12

    def __init__(self, world):
        self.world = world
        self.tick_count = 0
        self._dirty = True
        self._pending_gates = {}
        self._wire_levels = {}

    def invalidate(self, _position=None):
        self._dirty = True

    def interact(self, position):
        name = self.world.name_at(position)
        state = dict(self.world.state_at(position))
        if name == "lever":
            state["enabled"] = not bool(state.get("enabled", False))
        elif name == "button":
            state["pressed_ticks"] = self.BUTTON_TICKS
        elif name == "door":
            state["manual_open"] = not bool(state.get("manual_open", False))
        else:
            return False
        self.world.set_redstone_state(position, **state)
        self.invalidate(position)
        return True

    def _source_power(self, position):
        name = self.world.name_at(position)
        if name == "torch":
            return 15
        state = self.world.state_at(position)
        if name == "lever" and state.get("enabled"):
            return 15
        if name in BUTTONS and int(state.get("pressed_ticks", 0)) > 0:
            return 15
        return 0

    def _emitter_power(self, position):
        name = self.world.name_at(position)
        if name in SOURCES:
            return self._source_power(position)
        if name == WIRE:
            return int(self._wire_levels.get(position, 0))
        if name in GATES:
            return int(self.world.state_at(position).get("power", 0))
        return 0

    def _direct_power(self, position):
        return max(
            (self._emitter_power(add(position, direction)) for direction in NEIGHBORS),
            default=0,
        )

    def _solid_power(self, position):
        # A source/wire/gate strongly powers an adjacent ordinary solid block.
        # The signal can activate a consumer beside that block, but does not
        # propagate through an arbitrary chain of solid blocks.
        return self._direct_power(position)

    def power_at(self, position):
        strongest = self._direct_power(position)
        for direction in NEIGHBORS:
            neighbor = add(position, direction)
            name = self.world.name_at(neighbor)
            if name is not None and not is_tracked(name) and is_solid(
                    name, self.world.state_at(neighbor)):
                strongest = max(strongest, self._solid_power(neighbor))
        return max(0, min(15, int(strongest)))

    def _gate_inputs(self, position, facing):
        direction = FACING.get(facing, FACING["north"])
        back = add(position, tuple(-value for value in direction))
        horizontal = direction[0] == 0
        left_offset = (-1, 0, 0) if horizontal else (0, 0, 1)
        right_offset = tuple(-value for value in left_offset)
        return (
            self._emitter_power(back),
            self._emitter_power(add(position, left_offset)),
            self._emitter_power(add(position, right_offset)),
        )

    def _solve_wires(self, positions):
        # Seed only from sources/gates, never from last tick's wire cache;
        # otherwise removing a source could leave a self-sustaining wire loop.
        self._wire_levels = {}
        levels = {position: 0 for position in positions
                  if self.world.name_at(position) == WIRE}
        heap = []
        for position in levels:
            power = self._direct_power(position)
            if power:
                levels[position] = power
                heappush(heap, (-power, position))
        while heap:
            negative, position = heappop(heap)
            power = -negative
            if power != levels.get(position):
                continue
            if power <= 1:
                continue
            for direction in NEIGHBORS:
                neighbor = add(position, direction)
                if neighbor not in levels:
                    continue
                candidate = power - 1
                if candidate > levels[neighbor]:
                    levels[neighbor] = candidate
                    heappush(heap, (-candidate, neighbor))
        self._wire_levels = levels
        for position, power in levels.items():
            if int(self.world.state_at(position).get("power", 0)) != power:
                self.world.set_redstone_state(position, power=power)

    def _update_gates(self, positions):
        for position in sorted(positions):
            name = self.world.name_at(position)
            if name not in GATES:
                continue
            state = self.world.state_at(position)
            back, left, right = self._gate_inputs(
                position, state.get("facing", "north")
            )
            if name == "logic_not":
                target = 0 if back else 15
            elif name == "logic_and":
                target = 15 if left and right else 0
            elif name == "logic_or":
                target = 15 if back or left or right else 0
            else:  # XOR: an odd number of powered inputs
                target = 15 if sum(bool(value) for value in (back, left, right)) % 2 else 0
            current = int(state.get("power", 0))
            pending = self._pending_gates.get(position)
            if target == current:
                self._pending_gates.pop(position, None)
                continue
            if pending is not None and pending[0] == target:
                if pending[1] <= self.tick_count:
                    self.world.set_redstone_state(position, power=target)
                    self._pending_gates.pop(position, None)
                    self._dirty = True
                continue
            self._pending_gates[position] = (target, self.tick_count + 1)

    def _update_consumers(self, positions):
        for position in sorted(positions):
            name = self.world.name_at(position)
            powered = self.power_at(position) > 0
            if name == "door":
                state = self.world.state_at(position)
                opened = powered or bool(state.get("manual_open", False))
                if bool(state.get("open", False)) != opened:
                    self.world.set_redstone_state(position, open=opened)
            elif name == "piston":
                state = self.world.state_at(position)
                extended = bool(state.get("extended", False))
                if powered and not extended:
                    if self._extend_piston(position, state.get("facing", "north")):
                        self.world.set_redstone_state(position, extended=True)
                elif not powered and extended:
                    self._retract_piston(position, state.get("facing", "north"))
                    self.world.set_redstone_state(position, extended=False)

    def _extend_piston(self, position, facing):
        direction = FACING.get(facing, FACING["north"])
        cursor = add(position, direction)
        moving = []
        for _ in range(self.PISTON_LIMIT + 1):
            name = self.world.name_at(cursor)
            if name is None:
                break
            if name in IMMOVABLE or len(moving) >= self.PISTON_LIMIT:
                return False
            moving.append(cursor)
            cursor = add(cursor, direction)
        else:
            return False

        moves = [(source, add(source, direction)) for source in reversed(moving)]
        head = add(position, direction)
        additions = {head: "piston_head"}
        if not self.world.apply_redstone_transaction(moves=moves, additions=additions):
            return False
        self.invalidate(position)
        return True

    def _retract_piston(self, position, facing):
        head = add(position, FACING.get(facing, FACING["north"]))
        if self.world.name_at(head) == "piston_head":
            self.world.apply_redstone_transaction(remove=(head,))
        self.invalidate(position)

    def tick(self):
        self.tick_count += 1
        positions = set(self.world.redstone_positions())
        for position in sorted(positions):
            if self.world.name_at(position) not in BUTTONS:
                continue
            remaining = int(self.world.state_at(position).get("pressed_ticks", 0))
            if remaining > 0:
                self.world.set_redstone_state(position, pressed_ticks=remaining - 1)
                self._dirty = True
        if self._pending_gates:
            self._dirty = True
        if not self._dirty:
            return False
        self._dirty = False
        self._solve_wires(positions)
        self._update_gates(positions)
        self._update_consumers(positions)
        return True

    def run(self, ticks=1):
        for _ in range(max(0, int(ticks))):
            self.tick()


class CircuitWorld:
    """Small in-memory adapter used by headless tests and dedicated logic."""

    def __init__(self):
        self.blocks = {}
        self.block_states = {}
        self.collidable = set()
        self._tracked = set()
        self.simulator = RedstoneSimulator(self)

    def name_at(self, position):
        return self.blocks.get(tuple(position))

    def state_at(self, position):
        return self.block_states.get(tuple(position), {})

    def redstone_positions(self):
        return frozenset(self._tracked)

    def _refresh_collision(self, position):
        name = self.blocks.get(position)
        if is_solid(name, self.state_at(position)):
            self.collidable.add(position)
        else:
            self.collidable.discard(position)

    def add_block(self, position, name, state=None):
        position = tuple(position)
        if position in self.blocks:
            return False
        self.blocks[position] = name
        self.block_states[position] = default_block_state(name)
        if state:
            self.block_states[position].update(state)
        if is_tracked(name):
            self._tracked.add(position)
        self._refresh_collision(position)
        self.simulator.invalidate(position)
        return True

    def remove_block(self, position):
        position = tuple(position)
        if position not in self.blocks or self.blocks[position] == "bedrock":
            return False
        del self.blocks[position]
        self.block_states.pop(position, None)
        self._tracked.discard(position)
        self.collidable.discard(position)
        self.simulator.invalidate(position)
        return True

    def set_redstone_state(self, position, **values):
        position = tuple(position)
        state = self.block_states.setdefault(position, {})
        state.update(values)
        self._refresh_collision(position)
        self.simulator.invalidate(position)

    def apply_redstone_transaction(self, remove=(), moves=(), additions=None):
        remove = {tuple(position) for position in remove}
        moves = [(tuple(source), tuple(target)) for source, target in moves]
        additions = {tuple(position): name for position, name in (additions or {}).items()}
        moving_sources = {source for source, _target in moves}
        occupied = set(self.blocks) - moving_sources - remove
        for _source, target in moves:
            if target in occupied:
                return False
        for position in additions:
            if position in occupied and position not in moving_sources:
                return False
        snapshots = {
            source: (self.blocks[source], dict(self.state_at(source)))
            for source, _target in moves if source in self.blocks
        }
        for position in remove | moving_sources:
            if position in self.blocks:
                self.remove_block(position)
        for source, target in moves:
            name, state = snapshots[source]
            self.add_block(target, name, state)
        for position, name in additions.items():
            if not self.add_block(position, name):
                return False
        self.simulator.invalidate()
        return True

    def tick(self, ticks=1):
        self.simulator.run(ticks)


__all__ = [
    "CONSUMERS", "CircuitWorld", "FACING", "GATES", "NEIGHBORS",
    "RedstoneSimulator", "SOURCES", "WIRE", "add", "default_block_state",
    "is_solid", "is_tracked",
]
