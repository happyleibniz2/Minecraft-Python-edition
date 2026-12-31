"""Puzzles Lib — native adaptation of Fuzs's PuzzlesLib library mod.

Puzzles Lib is the API foundation under Fuzs's mods (Visual Workbench and
friends): config v3, container helpers, block/conversion helpers, event
callbacks and data providers.  This engine already owns equivalents for all
of them — see README.md for the full family-by-family mapping.  This mod
exposes the two pieces dependent mods actually call through, as a service:

* ``container(scene, position, key, slots)`` — a persistent ``[name, count]``
  slot dict stored in the block's ``block_states`` entry.  This is the native
  counterpart of Puzzles Lib's ``ContainerSerializationHelper`` save/load:
  the dict persists with the world exactly like chest contents, and mods drop
  the stacks back when the block breaks (``block_state_removed``).  The
  Visual Workbench adaptation stores its crafting grid this way.
* ``EVENTS`` / ``listen(api, name, callback)`` — Puzzles-Lib/Fabric-style
  callback names mapped to this engine's mod events (the same pattern as the
  ``fabric-api`` shim).  Unknown names pass through unchanged, so engine
  events that already share a name work directly.

Config v3 (``ConfigCore``/``@Config``) is built on Forge's
``ModConfigSpec.Builder`` in the original; the ``forgeconfigapiport``
adaptation provides that foundation on top of the engine's persisted
settings, so config-dependent Fuzs mods use that service instead.
"""

MOD_ID = "puzzleslib"

#: Puzzles-Lib/Fabric-style callback names -> this engine's mod events.
EVENTS = {
    "client_tick": "client_tick",
    "client_tick_end": "client_tick",     # the engine ticks once per frame
    "render_world": "render_world",
    "hud_render": "render_hud",
    "container_render": "render_container",
    "key_pressed": "game_key",
    "container_key": "container_key",
    "item_used": "item_used",
    "block_added": "block_added",
    "block_removed": "block_removed",
    "block_state_removed": "block_state_removed",
    "living_hurt": "entity_hurt",
    "slot_drag": "slot_drag",
    "terrain_pass": "terrain_pass",
    "distant_terrain": "distant_terrain",
    "save": "world_save",
    "load": "world_load",
    "reset": "world_reset",
}


def container(scene, position, key="items", slots=range(27)):
    """Persistent ``[name, count]`` slots for one block position.

    The dict lives in ``scene.cubes.block_states[position][key]`` and is
    pre-filled with empty stacks for every slot in ``slots``.  It saves and
    loads with the world like chest contents; call sites that break the
    block should drop the stacks (see the ``block_state_removed`` event).
    """
    position = tuple(position)
    cubes = getattr(scene, "cubes", None)
    states = getattr(cubes, "block_states", None)
    if states is None:
        raise ValueError("container() needs a scene with cubes.block_states")
    state = states.setdefault(position, {})
    grid = state.setdefault(key, {})
    for slot in slots:
        grid.setdefault(slot, ["", 0])
    return grid


def listen(api, name, callback, **options):
    """Subscribe ``callback`` to a Puzzles-Lib-style event name.

    Mapped names resolve through :data:`EVENTS`; anything else is passed
    through unchanged (the engine's own event names work directly).
    """
    return api.subscribe(EVENTS.get(name, name), callback, **options)


class PuzzlesLib:
    """The service object handed to dependent mods.

    ``api.get_service('puzzleslib')()`` returns one of these; every helper
    is also available as a module-level function.
    """

    EVENTS = dict(EVENTS)

    def container(self, scene, position, key="items", slots=range(27)):
        return container(scene, position, key=key, slots=slots)

    def listen(self, api, name, callback, **options):
        return listen(api, name, callback, **options)


def pre_init(api):
    api.provide_service(lambda: PuzzlesLib())