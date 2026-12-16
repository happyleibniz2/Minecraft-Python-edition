"""Single-player ProjecT MACH flight adaptation.

The simulation in this module has no GL, image, window, or audio dependencies.
Only ``pre_init`` touches pyglet, and item registration is skipped headlessly.
All distances are metres and all velocities are metres per second.
"""

import math

MOD_INFO = {
    "id": "projectmach",
    "version": "1.1.10-hotfix-python.1",
    "dependencies": (),
}

ITEM_NAME = "mach_drive"
SAVE_VERSION = 1
MACH_1 = 343.0
MPS_TO_KMH = 3.6

# Pyglet key symbols (pyglet.window.key).  Numeric values keep the physics
# runtime independent of pyglet and match host.keys_down exactly.
KEY_W = 119
KEY_S = 115
KEY_R = 114
KEY_F = 102
KEY_SPACE = 32
KEY_LSHIFT = 65505
KEY_LCTRL = 65507

STAGE_NAMES = ("CRUISE", "PUSH", "MAX", "OVERDRIVE")
STAGE_SPEEDS = (60.0, 150.0, MACH_1, 500.0)
STAGE_ACCELERATION = (24.0, 42.0, 68.0, 105.0)
STAGE_FUEL_PER_SECOND = (0.45, 1.25, 3.5, 10.0)
STAGE_HEAT_PER_SECOND = (2.0, 7.0, 14.0, 31.0)
MAX_SPEED = STAGE_SPEEDS[-1]
VERTICAL_SPEED = 24.0
BRAKE_DECELERATION = 110.0
UNPOWERED_DECELERATION = 12.0
FUEL_CAPACITY = 1000.0
COAL_FUEL = 250.0
HEAT_CAPACITY = 100.0
HEAT_RECOVERY = 35.0
COOLING_PER_SECOND = 6.0
OVERDRIVE_CHARGE_SECONDS = 2.5
OVERDRIVE_BURN_SECONDS = 6.0
OVERDRIVE_COOLDOWN_SECONDS = 7.0
MAX_DT = 0.05
MAX_SUBSTEP = 0.40
MAX_SUBSTEPS = 96

_MILESTONES = (
    (1000.0, "kilometer"),
    (10000.0, "ten_kilometers"),
    (100000.0, "hundred_kilometers"),
)
_BACKGROUND = (7, 14, 24, 205)
_FUEL_BACK = (35, 48, 57, 255)
_FUEL = (76, 205, 255, 255)
_HEAT_BACK = (57, 39, 35, 255)
_HEAT = (255, 126, 65, 255)
_TEXT = (222, 239, 247)
_MUTED = (153, 180, 193)
_WARNING = (255, 157, 92)


def _finite(value, default=0.0):
    """Convert untrusted numbers to finite floats without propagating NaNs."""
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return value if math.isfinite(value) else float(default)


def _clamp(value, low, high):
    return low if value < low else high if value > high else value


def _bounded(value, low, high, default=0.0):
    return _clamp(_finite(value, default), low, high)


class FlightState:
    """Serializable drive state plus reusable vectors for the hot physics path."""

    __slots__ = (
        "equipped", "stage", "throttle", "fuel", "heat", "velocity",
        "charge", "overdrive", "burnout", "cooldown", "heat_lock",
        "fuel_cutoff", "distance_m", "flight_seconds", "top_speed_mps",
        "speed_mps", "milestones", "notice", "_r_down", "_f_down",
        "_target",
    )

    def __init__(self):
        self.equipped = False
        self.stage = 0
        self.throttle = 0.0
        self.fuel = FUEL_CAPACITY
        self.heat = 0.0
        self.velocity = [0.0, 0.0, 0.0]
        self.charge = 0.0
        self.overdrive = 0.0
        self.burnout = 0.0
        self.cooldown = 0.0
        self.heat_lock = False
        self.fuel_cutoff = False
        self.distance_m = 0.0
        self.flight_seconds = 0.0
        self.top_speed_mps = 0.0
        self.speed_mps = 0.0
        self.milestones = set()
        self.notice = ""
        self._r_down = False
        self._f_down = False
        self._target = [0.0, 0.0, 0.0]

    @property
    def stage_name(self):
        if self.overdrive > 0.0:
            return STAGE_NAMES[3]
        if self.burnout > 0.0:
            return "BURNOUT"
        return STAGE_NAMES[self.stage]

    def stop_motion(self):
        self.velocity[0] = self.velocity[1] = self.velocity[2] = 0.0
        self.speed_mps = 0.0
        self.throttle = 0.0
        self.charge = 0.0
        self.overdrive = 0.0


def get_state(player, create=True):
    """Return the drive attached to *player*; useful for pure Python tests."""
    state = getattr(player, "_projectmach_state", None)
    if state is None and create:
        state = FlightState()
        setattr(player, "_projectmach_state", state)
    return state


def _show(scene, text):
    gui = getattr(scene, "gui", None)
    show = getattr(gui, "showText", None)
    if callable(show):
        show(text)


def _stack_name(stack):
    if isinstance(stack, str):
        return stack
    try:
        return str(stack[0])
    except (IndexError, KeyError, TypeError):
        return ""


def _stack_count(stack):
    if isinstance(stack, str):
        return 1
    try:
        return max(0, int(stack[1]))
    except (IndexError, KeyError, TypeError, ValueError, OverflowError):
        return 0


def _consume_stack(player, stack, slot):
    """Consume one item from the borrowed stack, or its backing inventory."""
    if isinstance(stack, list) and len(stack) >= 2:
        stack[1] -= 1
        if stack[1] <= 0:
            stack[:] = ["", 0]
        return True
    inventory = getattr(player, "inventory", None)
    slots = getattr(inventory, "inventory", None)
    if slots is not None:
        try:
            backing = slots[slot]
        except (IndexError, KeyError, TypeError):
            return False
        if backing is stack and isinstance(backing, list) and len(backing) >= 2:
            backing[1] -= 1
            if backing[1] <= 0:
                backing[:] = ["", 0]
            return True
        if isinstance(backing, (list, tuple)) and len(backing) >= 2:
            remaining = _stack_count(backing) - 1
            slots[slot] = [backing[0], remaining] if remaining else ["", 0]
            return True
    return False


def item_used(scene, player, stack, slot, block, placement, entity):
    """Equip/unequip the drive, or consume coal to refuel an equipped drive.

    Returning True tells the host that this use was handled and normal block /
    entity interaction must not also run.  Other items remain untouched.
    """
    del block, placement, entity
    name = _stack_name(stack)
    count = _stack_count(stack)
    state = get_state(player, create=name in (ITEM_NAME, "coal", "coal_ore"))

    if name == ITEM_NAME and count > 0:
        state.equipped = not state.equipped
        state.stop_motion()
        state.burnout = 0.0
        state.notice = ""
        if not state.equipped:
            _reset_player_motion(player)
        _show(scene, "Mach Drive equipped" if state.equipped else "Mach Drive unequipped")
        return True

    if name in ("coal", "coal_ore") and count > 0 and state is not None and state.equipped:
        if state.fuel >= FUEL_CAPACITY - 1e-6:
            _show(scene, "Mach Drive fuel is full")
            return True
        if not _consume_stack(player, stack, slot):
            return True
        state.fuel = min(FUEL_CAPACITY, state.fuel + COAL_FUEL)
        state.fuel_cutoff = False
        state.notice = "COAL +250 FUEL"
        _show(scene, "Mach Drive refuelled (+{0:g})".format(COAL_FUEL))
        return True
    return False


def _reset_player_motion(player):
    for name in ("dy", "velocity_x", "velocity_z", "fall_distance", "playerFallY"):
        if hasattr(player, name):
            try:
                setattr(player, name, 0.0)
            except (AttributeError, TypeError):
                pass


def _begin_burnout(state, notice, heat=False, fuel=False,
                   burnout=1.2, cooldown=OVERDRIVE_COOLDOWN_SECONDS):
    state.overdrive = 0.0
    state.charge = 0.0
    state.burnout = max(state.burnout, burnout)
    state.cooldown = max(state.cooldown, cooldown)
    state.notice = notice
    if heat:
        state.heat_lock = True
    if fuel:
        state.fuel_cutoff = True


def _update_stage_keys(state, keys):
    r_down = KEY_R in keys
    f_down = KEY_F in keys
    if r_down and not state._r_down and state.overdrive <= 0.0:
        state.stage = min(2, state.stage + 1)
        state.charge = 0.0
        state.notice = STAGE_NAMES[state.stage]
        if state.stage == 1:
            state.milestones.add("push")
        elif state.stage == 2:
            state.milestones.add("max")
    if f_down and not state._f_down and state.overdrive <= 0.0:
        state.stage = max(0, state.stage - 1)
        state.charge = 0.0
        state.notice = STAGE_NAMES[state.stage]
    state._r_down = r_down
    state._f_down = f_down


def _update_drive(state, dt, forward, brake, boost, vertical):
    state.cooldown = max(0.0, state.cooldown - dt)
    state.burnout = max(0.0, state.burnout - dt)
    state.fuel_cutoff = state.fuel <= 0.0
    if state.heat_lock and state.heat <= HEAT_RECOVERY and state.cooldown <= 0.0:
        state.heat_lock = False
        state.notice = "ENGINE READY"

    can_fire = (not state.fuel_cutoff and not state.heat_lock
                and state.burnout <= 0.0)
    if brake:
        state.throttle = max(0.0, state.throttle - 2.2 * dt)
        if state.overdrive > 0.0:
            _begin_burnout(state, "OVERDRIVE ABORTED")
    elif can_fire:
        if forward:
            state.throttle = min(1.0, state.throttle + 0.55 * dt)
        else:
            state.throttle = max(0.0, state.throttle - 0.075 * dt)
    else:
        state.throttle = max(0.0, state.throttle - 0.7 * dt)

    charging = (can_fire and state.overdrive <= 0.0 and state.stage == 2
                and boost and forward and not brake and state.throttle >= 0.65
                and state.cooldown <= 0.0)
    if charging:
        state.charge = min(1.0, state.charge + dt / OVERDRIVE_CHARGE_SECONDS)
        state.heat += 2.5 * dt
        if state.charge >= 1.0:
            state.overdrive = OVERDRIVE_BURN_SECONDS
            state.notice = "OVERDRIVE"
            state.milestones.add("overdrive")
    elif state.overdrive <= 0.0:
        state.charge = max(0.0, state.charge - dt / 1.5)

    active_stage = 3 if state.overdrive > 0.0 else state.stage
    demand = max(state.throttle, abs(vertical) * 0.25)
    powered = can_fire and demand > 0.001 and not brake
    if powered:
        state.fuel = max(0.0, state.fuel -
                         STAGE_FUEL_PER_SECOND[active_stage] * demand * dt)
        state.heat += STAGE_HEAT_PER_SECOND[active_stage] * demand * dt
    cooling = COOLING_PER_SECOND * (1.6 if not powered or brake else 1.0)
    state.heat = _clamp(state.heat - cooling * dt, 0.0, HEAT_CAPACITY)

    if state.overdrive > 0.0:
        state.overdrive = max(0.0, state.overdrive - dt)
        if state.overdrive <= 0.0:
            _begin_burnout(state, "OVERDRIVE COOLDOWN")
    if state.fuel <= 0.0 and not state.fuel_cutoff:
        _begin_burnout(state, "FUEL EMPTY - USE COAL", fuel=True)
    elif state.fuel <= 0.0:
        state.fuel_cutoff = True
        state.overdrive = 0.0
        state.charge = 0.0
    if state.heat >= HEAT_CAPACITY - 1e-6 and not state.heat_lock:
        _begin_burnout(state, "OVERHEAT - COOLING", heat=True,
                       burnout=2.0, cooldown=8.0)

    return (not state.fuel_cutoff and not state.heat_lock
            and state.burnout <= 0.0 and not brake)


def _approach_velocity(state, dt, sight, vertical, powered, brake):
    velocity = state.velocity
    if powered:
        stage = 3 if state.overdrive > 0.0 else state.stage
        target_speed = STAGE_SPEEDS[stage] * state.throttle
        desired_x = sight[0] * target_speed
        desired_y = sight[1] * target_speed + vertical * VERTICAL_SPEED
        desired_z = sight[2] * target_speed
        acceleration = STAGE_ACCELERATION[stage]
    else:
        desired_x = desired_y = desired_z = 0.0
        acceleration = BRAKE_DECELERATION if brake else UNPOWERED_DECELERATION

    dx = desired_x - velocity[0]
    dy = desired_y - velocity[1]
    dz = desired_z - velocity[2]
    difference = math.sqrt(dx * dx + dy * dy + dz * dz)
    maximum = acceleration * dt
    if difference > maximum and difference > 1e-12:
        scale = maximum / difference
        velocity[0] += dx * scale
        velocity[1] += dy * scale
        velocity[2] += dz * scale
    else:
        velocity[0] = desired_x
        velocity[1] = desired_y
        velocity[2] = desired_z

    speed = math.sqrt(velocity[0] ** 2 + velocity[1] ** 2 + velocity[2] ** 2)
    if speed > MAX_SPEED and speed > 0.0:
        scale = MAX_SPEED / speed
        velocity[0] *= scale
        velocity[1] *= scale
        velocity[2] *= scale
        speed = MAX_SPEED
    state.speed_mps = speed


def _move_collided(state, player, dt):
    """Advance through player.collide in short segments; never set a far target."""
    vx, vy, vz = state.velocity
    length = math.sqrt((vx * dt) ** 2 + (vy * dt) ** 2 + (vz * dt) ** 2)
    if length <= 1e-12:
        return 0.0
    steps = min(MAX_SUBSTEPS, max(1, int(math.ceil(length / MAX_SUBSTEP))))
    step_dt = dt / steps
    step_x, step_y, step_z = vx * step_dt, vy * step_dt, vz * step_dt
    target = state._target
    travelled = 0.0
    position = player.position
    collide = player.collide

    for _ in range(steps):
        old_x, old_y, old_z = position[0], position[1], position[2]
        target[0] = old_x + step_x
        target[1] = old_y + step_y
        target[2] = old_z + step_z
        resolved = collide(target)
        try:
            x = _finite(resolved[0], old_x)
            y = _finite(resolved[1], old_y)
            z = _finite(resolved[2], old_z)
        except (IndexError, TypeError):
            break
        # A corrupt collision implementation must not inject non-finite physics.
        position[0], position[1], position[2] = x, y, z
        travelled += math.sqrt((x - old_x) ** 2 + (y - old_y) ** 2
                               + (z - old_z) ** 2)
        if abs(x - target[0]) > 1e-7:
            state.velocity[0] = step_x = 0.0
        if abs(y - target[1]) > 1e-7:
            state.velocity[1] = step_y = 0.0
        if abs(z - target[2]) > 1e-7:
            state.velocity[2] = step_z = 0.0
    return travelled


def _record_progress(state, dt, travelled):
    state.flight_seconds += dt
    state.distance_m += travelled
    speed = math.sqrt(state.velocity[0] ** 2 + state.velocity[1] ** 2
                      + state.velocity[2] ** 2)
    state.speed_mps = speed
    state.top_speed_mps = max(state.top_speed_mps, speed)
    if state.flight_seconds > 0.0:
        state.milestones.add("first_flight")
    if speed >= MACH_1:
        state.milestones.add("sound_barrier")
    for distance, name in _MILESTONES:
        if state.distance_m >= distance:
            state.milestones.add(name)


def player_movement(scene, player, dt):
    """Replace vanilla movement for one tick while the drive is equipped.

    The host invokes this after damage and mouse-look processing.  Returning
    False delegates to vanilla; True means this function handled all movement.
    """
    state = get_state(player, create=False)
    if state is None or not state.equipped:
        return False
    if getattr(player, "playerDead", False) or getattr(player, "is_spectator", False):
        state.stop_motion()
        return False
    allow = getattr(scene, "allowEvents", None)
    if allow is not None and not allow.get("movePlayer", True):
        return False
    if not callable(getattr(player, "collide", None)):
        return False

    dt = _bounded(dt, 0.0, MAX_DT)
    host = getattr(scene, "host", None)
    keys = getattr(host, "keys_down", ())
    _update_stage_keys(state, keys)
    forward = KEY_W in keys
    brake = KEY_S in keys
    boost = KEY_LCTRL in keys
    vertical = int(KEY_SPACE in keys) - int(KEY_LSHIFT in keys)
    powered = _update_drive(state, dt, forward, brake, boost, vertical)

    rotation = getattr(player, "rotation", (0.0, 0.0))
    pitch = math.radians(-_finite(rotation[0]))
    yaw = math.radians(_finite(rotation[1]))
    horizontal = math.cos(pitch)
    sight = (math.sin(yaw) * horizontal, math.sin(pitch), -math.cos(yaw) * horizontal)
    _approach_velocity(state, dt, sight, vertical, powered, brake)
    travelled = _move_collided(state, player, dt) if dt > 0.0 else 0.0
    _record_progress(state, dt, travelled)

    _reset_player_motion(player)
    if hasattr(player, "velocity_x"):
        player.velocity_x = state.velocity[0]
    if hasattr(player, "velocity_z"):
        player.velocity_z = state.velocity[2]
    if hasattr(player, "bInAir"):
        player.bInAir = True
    if hasattr(player, "is_sprinting"):
        player.is_sprinting = state.stage > 0 and state.throttle > 0.1
    set_shift = getattr(player, "setShift", None)
    if callable(set_shift):
        set_shift(False, dt)
    return True


def world_save(scene):
    """Return a JSON-safe snapshot consumed by the host's world save data."""
    player = getattr(scene, "player", None)
    state = get_state(player, create=False) if player is not None else None
    if state is None:
        state = FlightState()
    return {
        "version": SAVE_VERSION,
        "equipped": bool(state.equipped),
        "stage": int(state.stage),
        "throttle": float(state.throttle),
        "fuel": float(state.fuel),
        "heat": float(state.heat),
        "velocity": [float(component) for component in state.velocity],
        "charge": float(state.charge),
        "overdrive": float(state.overdrive),
        "burnout": float(state.burnout),
        "cooldown": float(state.cooldown),
        "heat_lock": bool(state.heat_lock),
        "fuel_cutoff": bool(state.fuel_cutoff),
        "distance_m": float(state.distance_m),
        "flight_seconds": float(state.flight_seconds),
        "top_speed_mps": float(state.top_speed_mps),
        "milestones": sorted(state.milestones),
        "notice": str(state.notice)[:96],
    }


def world_load(scene, data):
    """Restore validated state; malformed or future save data is ignored safely."""
    player = getattr(scene, "player", None)
    if player is None:
        return
    state = FlightState()
    setattr(player, "_projectmach_state", state)
    _reset_player_motion(player)
    if not isinstance(data, dict) or data.get("version", SAVE_VERSION) != SAVE_VERSION:
        return
    state.equipped = bool(data.get("equipped", False))
    state.stage = int(_bounded(data.get("stage"), 0, 2))
    state.throttle = _bounded(data.get("throttle"), 0.0, 1.0)
    state.fuel = _bounded(data.get("fuel"), 0.0, FUEL_CAPACITY, FUEL_CAPACITY)
    state.heat = _bounded(data.get("heat"), 0.0, HEAT_CAPACITY)
    velocity = data.get("velocity", ())
    if isinstance(velocity, (list, tuple)) and len(velocity) >= 3:
        for axis in range(3):
            state.velocity[axis] = _bounded(velocity[axis], -MAX_SPEED, MAX_SPEED)
        speed = math.sqrt(sum(component * component for component in state.velocity))
        if speed > MAX_SPEED and speed > 0.0:
            for axis in range(3):
                state.velocity[axis] *= MAX_SPEED / speed
    state.charge = _bounded(data.get("charge"), 0.0, 1.0)
    state.overdrive = _bounded(data.get("overdrive"), 0.0, OVERDRIVE_BURN_SECONDS)
    state.burnout = _bounded(data.get("burnout"), 0.0, 10.0)
    state.cooldown = _bounded(data.get("cooldown"), 0.0, 60.0)
    state.heat_lock = bool(data.get("heat_lock", False))
    state.fuel_cutoff = bool(data.get("fuel_cutoff", state.fuel <= 0.0))
    state.distance_m = _bounded(data.get("distance_m"), 0.0, 1e15)
    state.flight_seconds = _bounded(data.get("flight_seconds"), 0.0, 1e12)
    state.top_speed_mps = _bounded(data.get("top_speed_mps"), 0.0, MAX_SPEED)
    milestones = data.get("milestones", ())
    if isinstance(milestones, (list, tuple, set, frozenset)):
        state.milestones.update(str(value)[:64] for value in list(milestones)[:64])
    state.notice = str(data.get("notice", ""))[:96]


def world_reset(scene):
    """Drop all drive progress and transient input for a newly reset world."""
    player = getattr(scene, "player", None)
    if player is not None:
        setattr(player, "_projectmach_state", FlightState())
        _reset_player_motion(player)


def render_hud(scene, dt):
    """Queue a small native text/rectangle HUD; do nothing without a GUI."""
    del dt
    player = getattr(scene, "player", None)
    state = get_state(player, create=False) if player is not None else None
    if state is None or not state.equipped:
        return False
    gui = getattr(scene, "gui", None)
    renderer = getattr(gui, "renderer", None)
    if renderer is None or not callable(getattr(renderer, "text", None)):
        return False

    height = max(190, _finite(getattr(scene, "HEIGHT", 190), 190))
    panel_y = height - 176.0
    renderer.rect(10.0, panel_y, 308.0, 166.0, color=_BACKGROUND, layer=60)
    renderer.text("MACH DRIVE  " + state.stage_name, 20.0, height - 18.0,
                  size=13, color=_TEXT, anchor_y="top", layer=61)
    renderer.text("{0:6.1f} m/s   {1:7.1f} km/h".format(
        state.speed_mps, state.speed_mps * MPS_TO_KMH),
        20.0, height - 39.0, size=12, color=_TEXT, anchor_y="top", layer=61)
    renderer.text("Mach {0:.3f}   (Mach 1 = 343 m/s)".format(state.speed_mps / MACH_1),
                  20.0, height - 57.0, size=10, color=_MUTED,
                  anchor_y="top", layer=61)

    renderer.text("FUEL {0:5.1f}%".format(state.fuel / FUEL_CAPACITY * 100.0),
                  20.0, height - 78.0, size=10, color=_TEXT, anchor_y="top", layer=61)
    renderer.rect(94.0, height - 82.0, 210.0, 7.0, color=_FUEL_BACK, layer=61)
    renderer.rect(94.0, height - 82.0, 210.0 * state.fuel / FUEL_CAPACITY, 7.0,
                  color=_FUEL, layer=62)
    heat_color = _WARNING if state.heat >= 75.0 else _HEAT
    renderer.text("HEAT {0:5.1f}%".format(state.heat), 20.0, height - 96.0,
                  size=10, color=heat_color, anchor_y="top", layer=61)
    renderer.rect(94.0, height - 100.0, 210.0, 7.0, color=_HEAT_BACK, layer=61)
    renderer.rect(94.0, height - 100.0, 210.0 * state.heat / HEAT_CAPACITY, 7.0,
                  color=heat_color, layer=62)

    if state.fuel_cutoff:
        status = "FUEL CUTOFF - right-click coal"
    elif state.heat_lock:
        status = "HEAT CUTOFF - cooling"
    elif state.overdrive > 0.0:
        status = "OVERDRIVE burn {0:.1f}s".format(state.overdrive)
    elif state.burnout > 0.0:
        status = "BURNOUT {0:.1f}s".format(state.burnout)
    elif state.cooldown > 0.0:
        status = "OD cooldown {0:.1f}s".format(state.cooldown)
    elif state.charge > 0.0:
        status = "OD charge {0:3.0f}%".format(state.charge * 100.0)
    else:
        status = state.notice or "W throttle | S brake | R/F stage"
    renderer.text(status, 20.0, height - 119.0, size=10, color=_WARNING,
                  anchor_y="top", layer=61)
    renderer.text("Mileage {0:.3f} km   Milestones {1}".format(
        state.distance_m / 1000.0, len(state.milestones)),
        20.0, height - 138.0, size=10, color=_MUTED, anchor_y="top", layer=61)
    renderer.text("Space/Shift vertical | LCtrl charge OD | coal refuel",
                  20.0, height - 156.0, size=9, color=_MUTED,
                  anchor_y="top", layer=61)
    return True


def pre_init(api):
    """Eagerly register events; decode the original item texture only with GUI."""
    import pyglet

    pyglet.options["shadow_window"] = False
    pyglet.options["audio"] = ("silent",)
    api.subscribe("item_used", item_used)
    api.subscribe("player_movement", player_movement)
    api.subscribe("world_save", world_save)
    api.subscribe("world_load", world_load)
    api.subscribe("world_reset", world_reset)
    api.subscribe("render_hud", render_hud)
    if not pyglet.options["headless"]:
        api.register_item(ITEM_NAME, api.get_asset_path("assets/mach_drive.png"), 1)


__all__ = (
    "FlightState", "MACH_1", "MPS_TO_KMH", "get_state", "item_used",
    "player_movement", "world_save", "world_load", "world_reset",
    "render_hud", "pre_init",
)
