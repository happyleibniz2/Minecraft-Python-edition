"""Forge-inspired Python mod loader with safe ``.mcpymod`` extraction.

Mods live in ``mods/`` as ``name.mcpymod``, ``name.py`` or ``name/mod.py`` and
expose optional ``pre_init(api)``, ``init(api)`` and ``post_init(api)`` hooks.
Archives use root ``mod.json`` metadata; loose mods use optional ``MOD_INFO``.
"""

import atexit
import gc as python_gc
import importlib.util
import json
import logging
import os
import shutil
import stat
import struct
import sys
import tempfile
import traceback
import uuid
import zipfile
from collections import defaultdict

# Must run before pyglet.gl is imported: pyglet 2.x otherwise creates a hidden
# 1x1 shadow window and a second GL context, and the game must own exactly one
# window/context.
import pyglet
pyglet.options['shadow_window'] = False
from OpenGL.GL import *

from game.Mod.forge.content_api import (
    ContentRegistry, ELEMENT_KINDS, ElementRecord, normalize_kind, schema_for,
)
from game.Mod.forge.placeholders import PlaceholderRegistry


class EventBus:
    CONSUMABLE = frozenset(('game_scroll', 'game_key', 'container_key', 'container_click', 'render_player', 'slot_drag', 'item_used', 'player_movement'))

    def __init__(self, loader=None):
        self.listeners = defaultdict(list)
        self.listener_owners = defaultdict(dict)
        self.listener_errors = defaultdict(int)
        self.MAX_LISTENER_ERRORS = 3
        self.loader = loader

    def subscribe(self, event, callback, *, capture=False):
        if capture and event not in self.CONSUMABLE:
            raise ValueError(f'Cannot capture a non-input event: {event}')
        if callback not in self.listeners[event]:
            if capture:
                self.listeners[event].insert(0, callback)
            else:
                self.listeners[event].append(callback)
            owner = self.loader.current_mod if self.loader is not None else None
            self.listener_owners[event][callback] = owner
        return callback

    def remove_owner(self, owner):
        for event, callbacks in list(self.listeners.items()):
            callbacks[:] = [
                callback for callback in callbacks
                if self.listener_owners[event].get(callback) != owner
            ]
            self.listener_owners[event] = {
                callback: callback_owner
                for callback, callback_owner in self.listener_owners[event].items()
                if callback_owner != owner
            }

    def post(self, event, *, include_owners=False, data_by_owner=False, **payload):
        """Dispatch an event, optionally retaining owners for save/load hooks.

        Normal events keep their original list-of-results API. ``include_owners``
        is used by world saving to associate returned state with its mod, while
        ``data_by_owner`` gives each restore listener only its own dictionary.
        """
        results = []
        if not self.listeners.get(event):
            return results
        if self.loader is not None:
            self.loader._begin_dispatch()
        try:
            for callback in self.listeners.get(event, ())[:]:
                if callback not in self.listeners.get(event, ()):
                    continue
                previous_owner = self.loader.current_mod if self.loader is not None else None
                owner = None
                if self.loader is not None:
                    owner = self.listener_owners[event].get(callback)
                    if owner in self.loader._pending_unloads:
                        continue
                    self.loader.current_mod = owner
                callback_payload = payload
                if data_by_owner:
                    callback_payload = dict(payload)
                    states = payload.get("data", {})
                    callback_payload["data"] = states.get(owner, {}) if isinstance(states, dict) else {}
                try:
                    if self.loader is not None:
                        result = self.loader._invoke_event_callback(
                            owner, event, callback, callback_payload,
                        )
                    else:
                        result = callback(**callback_payload)
                    results.append((owner, result) if include_owners else result)
                    if result is True and event in self.CONSUMABLE:
                        break
                except Exception as error:
                    logging.exception("Mod event '%s' failed in %r", event, callback)
                    if event in ('world_save','world_load'):
                        raise ValueError(f'{owner or "World"}: {event} failed') from error
                    key = (event, callback)
                    self.listener_errors[key] += 1
                    if self.listener_errors[key] >= self.MAX_LISTENER_ERRORS:
                        self.listeners[event] = [
                            item for item in self.listeners.get(event, ()) if item is not callback
                        ]
                        self.listener_owners[event].pop(callback, None)
                        logging.warning(
                            "Unsubscribed %r from event '%s' after %d failures",
                            callback, event, self.MAX_LISTENER_ERRORS,
                        )
                finally:
                    if self.loader is not None:
                        self.loader.current_mod = previous_owner
        finally:
            if self.loader is not None:
                self.loader._end_dispatch()
        return results


class ForgeAPI:
    def __init__(self, loader):
        self.loader = loader
        self.scene = loader.gl
        self.events = loader.events
        self.services = {}
        self.item_owners = {}

    def _record_item_owner(self,name):
        self.loader._record_mapping_change(self.item_owners,name)
        self.item_owners[name] = self.loader.current_mod

    def provide_service(self, factory):
        owner = self.loader.current_mod
        if not owner or not callable(factory):
            raise ValueError('A mod hook and callable service are required')
        self.loader._record_mapping_change(self.services, owner)
        self.services[owner] = factory

    def get_service(self, mod_id):
        if mod_id not in self.loader._dependencies.get(self.loader.current_mod, ()):
            raise ValueError('Declare the service provider as a dependency first')
        return self.services[mod_id]

    def on_unload(self, callback):
        """Release mod-owned render resources on failure, disable or shutdown."""
        self.loader._record_undo(callback)

    def register_world_component(self,kind,component):
        """Install one of the engine's named providers without handing out the scene."""
        kinds={'terrain_regions','biome_surface_pack','chunk_scheduler','distant_terrain','moving_lights'}
        if kind not in kinds or kind in vars(self.scene) or not self.loader.current_mod:
            raise ValueError(f'Unavailable world component: {kind}')
        scene=self.scene
        def detach():
            if vars(scene).get(kind) is not component: return
            world=getattr(scene,'worldGen',None)
            if kind=='biome_surface_pack' and world is not None: world.finish_partial_chunk()
            if kind=='chunk_scheduler' and world is not None:
                for future in world._prefetch.values(): future.cancel()
                world._prefetch.clear(); world._last_queue_center=None
            delattr(scene,kind)
            if kind=='biome_surface_pack': clear_tints()
        def clear_tints():
            cubes=getattr(scene,'cubes',None)
            if cubes is not None:
                for name in ('block_tint_cache','water_tint_cache','biome_cache'): getattr(cubes,name,{}).clear()
                for chunk in getattr(cubes,'render_chunks',{}).values(): chunk.mark_dirty()
        self.loader._record_undo(detach)
        setattr(scene,kind,component)
        if kind=='biome_surface_pack': clear_tints()

    def register_face_tiles(self, block_id, paths):
        from game.blocks.ConnectedTextures import FaceTiles

        block_id = self._valid_id(block_id)
        if len(paths) != 47:
            raise ValueError('Expected 47 CTM tile paths')
        paths = tuple(self.get_asset_path(p) for p in paths)
        groups = []
        if not pyglet.options['headless']:
            for path in paths:
                tex = pyglet.image.load(path).get_texture()
                glBindTexture(tex.target, tex.id)
                glTexParameteri(tex.target, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
                glTexParameteri(tex.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
                groups.append(pyglet.graphics.TextureGroup(tex))
        rules = getattr(self.scene, 'face_tiles', None)
        if rules is None:
            rules = self.scene.face_tiles = {}

        def invalidate():
            for chunk in getattr(getattr(self.scene, 'cubes', None), 'render_chunks', {}).values():
                chunk.mark_dirty()

        self.loader._record_undo(invalidate)
        self.loader._record_mapping_change(rules, block_id)
        rules[block_id] = FaceTiles(tuple(groups) or paths)
        invalidate()

    def subscribe(self, event, callback, *, capture=False):
        return self.events.subscribe(event, callback, capture=capture)

    def get_asset_path(self, relative_path):
        if self.loader.current_mod is None:
            raise RuntimeError("get_asset_path must be called from a mod hook or event")
        return self.loader.get_asset_path(self.loader.current_mod, relative_path)

    def register_entity(self, entity_id, factory):
        entity_id = self._valid_id(entity_id)
        if entity_id in self.scene.entity_types():
            raise ValueError(f"Registry id already exists: {entity_id}")
        self.loader._record_mapping_change(self.scene.mod_entity_types, entity_id)
        self.scene.mod_entity_types[entity_id] = factory
        self.events.post("entity_registered", entity_id=entity_id, factory=factory)

    def register_item(self, name, texture_path, stack_size=64):
        from game import Items
        from game.resourcepacks import load_image

        name = self._valid_id(name)
        self.loader._record_mapping_change(self.scene.texture, name)
        self.loader._record_mapping_change(self.scene.inventory_textures, name)

        self._record_item_owner(name)
        if pyglet.options['headless']:
            self.scene.texture[name] = self.scene.inventory_textures[name] = None
        else:
            icon = load_image(texture_path)
            texture = icon.get_texture()
            glBindTexture(texture.target, texture.id)
            glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
            glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
            self.scene.texture[name] = pyglet.graphics.TextureGroup(texture)
            icon.width = icon.height = 22
            self.scene.inventory_textures[name] = icon

        previous_stack = Items.CUSTOM_STACK_SIZES.get(name)
        was_non_block = name in Items.NON_BLOCK_ITEMS
        self.loader._record_undo(
            lambda: self._restore_item(name, previous_stack, was_non_block)
        )
        Items.register_item(name, stack_size)
        self.events.post("item_registered", name=name)

    def register_block(self, name, texture_paths, block_type="solid"):
        from game.resourcepacks import Asset, load_image
        name = self._valid_id(name)
        if isinstance(texture_paths, (str, os.PathLike, Asset)):
            texture_paths = [texture_paths] * 6
        if len(texture_paths) != 6:
            raise ValueError("register_block requires one texture or six face textures")

        self.loader._record_mapping_change(self.scene.block, name)
        self.loader._record_mapping_change(self.scene.texture, name)
        self.loader._record_mapping_change(self.scene.inventory_textures, name)
        self._record_item_owner(name)
        icons, groups = {}, {}
        for path in dict.fromkeys(texture_paths):
            if pyglet.options['headless']:
                icons[path] = groups[path] = None
            else:
                image = icons[path] = load_image(path)
                texture = image.get_texture()
                glBindTexture(texture.target, texture.id)
                glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
                glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
                groups[path] = pyglet.graphics.TextureGroup(texture)
        self.scene.block[name] = tuple(groups[path] for path in texture_paths)
        self.scene.texture[name] = self.scene.block[name][0]
        icon = icons[texture_paths[3]]
        if icon is not None:
            icon.width = icon.height = 22
        self.scene.inventory_textures[name] = icon
        if block_type == "alpha":
            already_alpha = name in self.scene.mod_alpha_textures
            self.loader._record_undo(lambda: self._restore_alpha(name, already_alpha))
            self.scene.mod_alpha_textures.add(name)
            if name not in self.scene.cubes.alpha_textures:
                self.scene.cubes.alpha_textures = tuple(self.scene.cubes.alpha_textures) + (name,)
        self.events.post("block_registered", name=name, block_type=block_type)

    def register_light_source(self, name, level=15):
        """Make a block emit block light (``level`` clamped to 0-15).

        Lets mods turn their own lamps, sconces and lanterns into real light
        sources.  The emission entry is removed on unload through the loader's
        undo stack, so disabling a mod never leaves stray light behind.
        """
        from game.Lighting.SectionLighting import BLOCK_EMISSION
        name = self._valid_id(name)
        level = max(0, min(15, int(level)))
        previous = BLOCK_EMISSION.get(name)
        self.loader._record_undo(lambda: self._restore_emission(name, previous))
        BLOCK_EMISSION[name] = level
        self.events.post("light_source_registered", name=name, level=level)

    @staticmethod
    def _restore_emission(name, previous):
        from game.Lighting.SectionLighting import BLOCK_EMISSION
        if previous is None:
            BLOCK_EMISSION.pop(name, None)
        else:
            BLOCK_EMISSION[name] = previous

    def register_spawn_egg(self, entity_id, primary, secondary):
        entity_id = self._valid_id(entity_id)
        if entity_id not in self.scene.mod_entity_types:
            raise ValueError(f"Entity {entity_id!r} is not registered")

        name = f"{entity_id}_spawn_egg"
        self.loader._record_mapping_change(self.scene.texture, name)
        self.loader._record_mapping_change(self.scene.inventory_textures, name)
        self._record_item_owner(name)
        self.scene.spawn_egg_items = getattr(self.scene, "spawn_egg_items", {})
        self.loader._record_undo(lambda name=name: self.scene.spawn_egg_items.pop(name, None))
        if pyglet.options["headless"]:
            # Registration is game logic, not a reason to initialize Pyglet's
            # image/window stack in the zero-window suite.
            self.scene.spawn_egg_items[name] = entity_id
            self.events.post(
                "spawn_egg_registered", entity_id=entity_id, item_name=name,
            )
            return

        base_path = os.path.join("textures", "items", "spawn_egg.png")
        overlay_path = os.path.join("textures", "items", "spawn_egg_overlay.png")

        def unpack(color):
            return ((color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF)

        def load_rgba(path):
            image = pyglet.image.load(path)
            width, height = image.width, image.height
            raw = image.get_image_data().get_data("RGBA", width * 4)
            rows = [bytearray(raw[y * width * 4:(y + 1) * width * 4]) for y in range(height)]
            rows.reverse()
            return width, height, rows

        def tint_over(base_rows, overlay_rows, width, height, base_color, overlay_color):
            out = bytearray(width * height * 4)
            for y in range(height):
                base_row = base_rows[y]
                overlay_row = overlay_rows[y] if overlay_rows else None
                for x in range(width):
                    offset = x * 4
                    br, bg, bb, ba = base_row[offset:offset + 4]
                    r = br * base_color[0] // 255
                    g = bg * base_color[1] // 255
                    b = bb * base_color[2] // 255
                    a = ba
                    if overlay_row is not None:
                        orr, og, ob, oa = overlay_row[offset:offset + 4]
                        if oa:
                            sr = orr * overlay_color[0] // 255
                            sg = og * overlay_color[1] // 255
                            sb = ob * overlay_color[2] // 255
                            alpha = oa / 255.0
                            r = int(sr * alpha + r * (1 - alpha))
                            g = int(sg * alpha + g * (1 - alpha))
                            b = int(sb * alpha + b * (1 - alpha))
                            a = max(a, oa)
                    target = (y * width + x) * 4
                    out[target:target + 4] = bytes((r, g, b, a))
            return bytes(out)

        layers = self.loader._spawn_egg_layers
        if layers is None:
            if not os.path.isfile(base_path):
                raise FileNotFoundError(f"Missing spawn egg base texture: {base_path}")
            width, height, base_rows = load_rgba(base_path)
            overlay_rows = None
            if os.path.isfile(overlay_path):
                overlay_width, overlay_height, overlay_rows = load_rgba(overlay_path)
                if (overlay_width, overlay_height) != (width, height):
                    overlay_rows = None
            layers = (width, height, base_rows, overlay_rows)
            self.loader._spawn_egg_layers = layers
        width, height, base_rows, overlay_rows = layers

        pixels = tint_over(
            base_rows,
            overlay_rows,
            width,
            height,
            unpack(primary),
            unpack(secondary),
        )
        image = pyglet.image.ImageData(width, height, "RGBA", pixels, pitch=-width * 4)
        texture = image.get_texture()
        glBindTexture(GL_TEXTURE_2D, texture.id)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)

        self.scene.texture[name] = pyglet.graphics.TextureGroup(texture)

        icon = pyglet.image.ImageData(width, height, "RGBA", pixels, pitch=-width * 4)
        icon.width = 22
        icon.height = 22
        self.scene.inventory_textures[name] = icon

        self.scene.spawn_egg_items[name] = entity_id
        self.events.post("spawn_egg_registered", entity_id=entity_id, item_name=name)

    # ------------------------------------------------------------ content API
    def register_element(self, kind, element_id, **fields):
        """Declare one content element of any supported kind.

        ``kind`` is one of :data:`content_api.ELEMENT_KINDS` (advancement,
        armor, biome, enchantment, recipe, ...).  Every registration is
        schema-validated, owner-tracked, rolled back with the mod, broadcast as
        ``element_registered``, and queryable through :meth:`get_elements`.

        Four kinds are additionally wired into the running engine:

        * ``block``        -> :meth:`register_block` (``textures``, ``block_type``)
        * ``item``         -> :meth:`register_item` (``texture``, ``stack_size``)
        * ``living_entity``-> :meth:`register_entity` when a callable ``factory``
        * ``command``      -> :meth:`register_command` (``handler``)
        """
        kind = normalize_kind(kind)
        schema = schema_for(kind)
        cleaned = schema.validate(fields)
        element_id = self._valid_id(element_id)
        owner = self.loader.current_mod
        if owner is None:
            raise RuntimeError(
                "register_element must be called from a mod hook or event"
            )
        if kind == "block":
            self.register_block(
                element_id, cleaned["textures"], cleaned.get("block_type", "solid"),
            )
        elif kind == "item":
            self.register_item(
                element_id, cleaned["texture"], cleaned.get("stack_size", 64),
            )
        elif kind == "living_entity" and callable(cleaned.get("factory")):
            self.register_entity(element_id, cleaned["factory"])
        elif kind == "command":
            return self.register_command(
                element_id, cleaned["handler"],
                cleaned.get("description", ""), cleaned.get("aliases", ()),
            )
        return self.loader.content.register(kind, element_id, owner, cleaned)

    def register_command(self, name, handler, description="", aliases=()):
        """Register ``/name`` as a mod command handled by ``handler``.

        The handler runs as ``handler(scene, args, raw)`` when the command is
        typed into the game's command input (``T``).  Built-in commands win;
        unknown commands fall through to mods.  Aliases are matched the same
        way and share the handler, description and rollback.
        """
        if not callable(handler):
            raise ValueError("A command handler must be callable")
        name = self._valid_id(name)
        aliases = tuple(dict.fromkeys(
            self._valid_id(alias) for alias in tuple(aliases or ())
        ))
        owner = self.loader.current_mod
        if owner is None:
            raise RuntimeError(
                "register_command must be called from a mod hook or event"
            )
        taken = set(self.loader.commands)
        for other in self.loader.commands.values():
            taken.update(tuple(other.get("aliases", ()) or ()))
        if name in taken:
            raise ValueError(f"Command already registered: {name!r}")
        for alias in aliases:
            if alias == name or alias in taken:
                raise ValueError(f"Command alias already in use: {alias!r}")
        record = self.loader.content.register(
            "command", name, owner,
            {"handler": handler, "description": str(description),
             "aliases": aliases},
        )
        self.loader.commands[name] = record

        def undo():
            self.loader.commands.pop(name, None)

        self.loader._record_undo(undo)
        return record

    def get_elements(self, kind=None):
        """Registered elements as a list of :class:`ElementRecord`.

        With ``kind`` only that kind's elements are returned; without it every
        registered element of every mod is listed.
        """
        content = self.loader.content
        if kind is None:
            return list(content.all().values())
        return list(content.by_kind(kind).values())

    def find_element(self, kind, element_id):
        """One registration by kind and id, or ``None`` when absent."""
        return self.loader.content.find(kind, element_id)

    def elements_by_owner(self, owner=None):
        """Elements grouped by owning mod id (or just ``owner``'s elements)."""
        content = self.loader.content
        if owner is not None:
            return content.by_owner(owner)
        return {
            mod_id: content.by_owner(mod_id)
            for mod_id in sorted(content.owner_count())
        }

    def element_kinds(self):
        """Sorted kinds that currently have at least one registration."""
        return self.loader.content.kinds()

    # -- per-mod config options (the mod's config menu) -------------------
    def register_setting(self, key, label, kind, default, choices=None,
                         minimum=None, maximum=None):
        """Declare a config option for the current mod.

        ``kind`` is ``bool``/``int``/``float``/``str`` (pass ``choices`` for an
        enum).  The option appears in the mod's config menu and its value is
        persisted across restarts; read it with :meth:`get_setting`.
        """
        manager = self.loader.runtime
        if manager is None:
            raise RuntimeError("Config options require the mod manager runtime")
        return manager.register_setting(
            self.loader.current_mod, key, label, kind, default,
            choices=choices, minimum=minimum, maximum=maximum,
        )

    def get_setting(self, key, default=None):
        """Current value of one of this mod's config options."""
        manager = self.loader.runtime
        if manager is None:
            return default
        return manager.get_setting(self.loader.current_mod, key, default)

    def set_setting(self, key, value):
        """Change and persist one of this mod's config options."""
        manager = self.loader.runtime
        if manager is None:
            return value
        return manager.set_setting(self.loader.current_mod, key, value)

    # -- %name% placeholders (Placeholder API port) ------------------------
    def register_placeholder(self, name, handler):
        """Register a ``%name%`` placeholder handler owned by the current mod.

        ``handler(context, argument)`` returns the replacement text, or
        ``None``/raises for "no value".  The registration is removed
        automatically when this mod unloads.
        """
        owner = self.loader.current_mod
        if owner is None:
            raise RuntimeError("register_placeholder must be called from a mod hook")
        return self.loader.placeholders.register(name, handler, owner)

    def resolve_placeholders(self, template, context=None):
        """Substitute every ``%name%`` tag in ``template`` using the registry."""
        return self.loader.placeholders.resolve(template, context)

    def list_placeholders(self):
        """Sorted names of every registered placeholder."""
        return self.loader.placeholders.names()

    def set_placeholder_options(self, enabled=None, on_unknown=None,
                                log_errors=None):
        """Tune global placeholder resolution behaviour.

        Used by the Placeholder mod to project its persisted config onto the
        registry.  ``on_unknown`` is ``"keep"`` (leave unresolved tags
        verbatim) or ``"empty"`` (blank them).
        """
        registry = self.loader.placeholders
        if enabled is not None:
            registry.enabled = bool(enabled)
        if on_unknown is not None:
            registry.strict = str(on_unknown).lower() == "empty"
        if log_errors is not None:
            registry.log_errors = bool(log_errors)

    def register_container_block(self, name, factory, can_open=None):
        """Let a mod define a block that opens its own container UI.

        ``factory(player, block, scene)`` builds and shows the inventory /
        crafting window when the block is right-clicked; ``can_open(player,
        block, scene)`` optionally gates whether it opens at all (default:
        always).  The registration is removed when the mod unloads.
        """
        name = self._valid_id(name)
        if not callable(factory):
            raise ValueError("Container block factory must be callable")
        registry = self.loader.container_blocks
        if name in registry:
            raise ValueError(f"Container block already registered: {name!r}")
        registry[name] = {"factory": factory, "can_open": can_open}
        self.loader._record_undo(lambda name=name: registry.pop(name, None))
        self.events.post("container_block_registered", name=name)
        return name

    def _restore_alpha(self, name, already_alpha):
        if already_alpha:
            return
        self.scene.mod_alpha_textures.discard(name)
        self.scene.cubes.alpha_textures = tuple(
            item for item in self.scene.cubes.alpha_textures if item != name
        )

    @staticmethod
    def _restore_item(name, previous_stack, was_non_block):
        from game import Items

        if previous_stack is None:
            Items.CUSTOM_STACK_SIZES.pop(name, None)
        else:
            Items.CUSTOM_STACK_SIZES[name] = previous_stack
        if not was_non_block:
            Items.NON_BLOCK_ITEMS.discard(name)

    @staticmethod
    def _valid_id(value):
        value = str(value).strip().lower()
        if not value or not all(character.isalnum() or character in "_-" for character in value):
            raise ValueError(f"Invalid registry id: {value!r}")
        return value


class ModLoader:
    MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
    MAX_CENTRAL_DIRECTORY_SIZE = 4 * 1024 * 1024
    MAX_ARCHIVE_FILES = 2048
    MAX_MANIFEST_SIZE = 64 * 1024
    MAX_MEMBER_NAME = 512
    MAX_ARCHIVE_SIZE = 128 * 1024 * 1024
    MAX_DEPENDENCIES = 128
    MAX_ID_LENGTH = 64
    MAX_VERSION_LENGTH = 64

    def __init__(self, gl=None, sound=None, settings=None, player=None, gui=None,
                 gc=None, mods_path="mods", runtime=None, source_filter=None):
        self.gl = gl
        self.sound = sound
        self.settings = settings
        self.player = player
        self.gui = gui
        self.garbage_collector = gc
        self.mods_path = os.path.abspath(os.fspath(mods_path))
        # Optional high-level ModManager runtime.  With no runtime this class
        # retains its original legacy API and lifecycle behavior.
        self.runtime = runtime
        self.source_filter = source_filter
        self.current_mod = None
        self.events = EventBus(self)
        self.api = ForgeAPI(self)
        # Declarative content/element registry shared by every mod.  It records
        # undo actions on this loader, so unloading or failing a mod removes the
        # elements it declared exactly like its block/item registrations.
        self.content = ContentRegistry(self)
        # Named %name% placeholder handlers shared by every mod (a port of the
        # Placeholder API's core); owner-tracked so unloading a mod removes the
        # placeholders it registered.
        self.placeholders = PlaceholderRegistry(self)
        # Mod-registered container blocks: block name -> {"factory", "can_open"}.
        # Lets a mod define a block that opens its own inventory/crafting UI,
        # consulted by game.blocks.BlockEvent alongside the built-in blocks.
        self.container_blocks = {}
        # name -> ElementRecord for the "command" kind, kept in a flat dict so
        # command dispatch is a single lookup instead of a registry scan.
        self.commands = {}
        self.loaded_mods = {}
        self.failed_mods = {}
        self._ordered = []
        self._dependencies = {}
        self._undo_actions = defaultdict(list)
        self._completed_phases = set()
        self._prepared = False
        self._mod_roots = {}
        self._archive_temp_dirs = {}
        self._pending_mod_cleanup = {}
        self._pending_archive_cleanup = set()
        self._closed = False
        self._dispatch_depth = 0
        self._pending_unloads = set()
        self._closing_requested = False
        # Decoded once per loader, shared by every mod spawn egg. Large entity
        # packs otherwise reopen and decode the same two images per mob.
        self._spawn_egg_layers = None
        self._atexit_callback = self.close
        atexit.register(self._atexit_callback)

    def discover(self):
        if not os.path.isdir(self.mods_path):
            return []
        candidates = []
        for entry in sorted(os.listdir(self.mods_path)):
            if entry.startswith("_"):
                continue
            path = os.path.join(self.mods_path, entry)
            if os.path.isfile(path) and entry.endswith((".py", ".mcpymod")):
                candidates.append(path)
            elif os.path.isdir(path):
                module = os.path.join(path, "mod.py")
                if os.path.isfile(module):
                    candidates.append(module)
        return candidates

    def load_all(self):
        self.load_pre_init()
        return self.load_remaining()

    def load_pre_init(self):
        if self._closed:
            raise RuntimeError("ModLoader is closed")
        self._prepare()
        self._run_phase("pre_init")
        self._retry_pending_cleanups()
        self._refresh_loaded_mods()
        return self.loaded_mods

    def load_remaining(self):
        self.load_pre_init()
        self._run_phase("init")
        self._retry_pending_cleanups()
        self._run_phase("post_init")
        self._retry_pending_cleanups()
        self._refresh_loaded_mods()
        logging.info("Loaded %d mods: %s", len(self.loaded_mods),
                     ", ".join(self.loaded_mods) or "none")
        return self.loaded_mods

    def load_dynamic(self, path):
        """Import and initialize one additional mod after startup.

        The manager loads dependencies first.  Completed lifecycle phases run
        immediately for the new module, while every failure remains isolated to
        that module and its registrations are rolled back.
        """
        if self._closed:
            raise RuntimeError("ModLoader is closed")
        if not self._prepared:
            raise RuntimeError("Initial mod loading must complete before dynamic loading")
        path = os.path.abspath(os.fspath(path))
        try:
            module = self._import_mod(path)
        except Exception as error:
            diagnostic = traceback.format_exc()
            self.failed_mods[path] = self._detach_exception(error)
            logging.error("Failed dynamically loading mod %s\n%s", path, diagnostic)
            return None

        mod_id = module.__mynnkraft_fallback_id__
        try:
            info = getattr(module, "MOD_INFO", {})
            if not isinstance(info, dict):
                raise TypeError("MOD_INFO must be a dictionary")
            mod_id = ForgeAPI._valid_id(info.get("id", mod_id))
            raw_dependencies = info.get("dependencies", ())
            if isinstance(raw_dependencies, str):
                raw_dependencies = (raw_dependencies,)
            dependencies = tuple(ForgeAPI._valid_id(item) for item in raw_dependencies)
            if self._module_for_id(mod_id) is not None:
                raise ValueError(f"Mod is already loaded: {mod_id}")
            missing = [item for item in dependencies if self._module_for_id(item) is None]
            if missing:
                raise ValueError(f"Missing loaded dependencies: {', '.join(missing)}")
        except Exception as error:
            self.failed_mods[mod_id] = self._detach_exception(error)
            self._cleanup_module(module)
            logging.exception("Invalid dynamically loaded mod %s", path)
            return None

        self._ordered.append((mod_id, module))
        self._dependencies[mod_id] = dependencies
        self._mod_roots[mod_id] = module.__mynnkraft_root__
        self._begin_dispatch()
        try:
            for phase in ("pre_init", "init", "post_init"):
                if phase not in self._completed_phases:
                    continue
                if not self._run_phase_for_mod(phase, mod_id, module):
                    break
        finally:
            self._end_dispatch()
        self._retry_pending_cleanups()
        self._refresh_loaded_mods()
        return self.loaded_mods.get(mod_id)

    def try_better(self):
        """Legacy entry point that executes the complete lifecycle."""
        return self.load_all()

    def post(self, event, **payload):
        return self.events.post(event, **payload)

    def find_command(self, name):
        """Return the command record for ``/name`` (alias-aware), else ``None``."""
        if not name:
            return None
        name = str(name).lstrip("/").strip().lower()
        record = self.commands.get(name)
        if record is not None:
            return record
        for other in self.commands.values():
            if name in tuple(other.get("aliases", ()) or ()):
                return other
        return None

    def dispatch_command(self, name, args, raw, scene=None, player=None):
        """Run a registered mod command.  Returns ``True`` when one handled it.

        The handler is invoked as ``handler(scene, args, raw)`` where ``args``
        is the list of words after the command name and ``raw`` is the full
        typed text.  A handler exception is logged and reported as handled so a
        buggy mod command can never crash the chat/command pipeline.
        """
        record = self.find_command(name)
        if record is None:
            return False
        handler = record.get("handler")
        if not callable(handler):
            return False
        try:
            handler(scene, list(args or ()), raw)
        except Exception:
            logging.exception("Mod command '/%s' failed", record.element_id)
        return True

    def _invoke_event_callback(self, owner, event, callback, payload):
        if self.runtime is not None and owner is not None:
            return self.runtime.invoke_event(owner, event, callback, payload)
        return callback(**payload)

    def _begin_dispatch(self):
        self._dispatch_depth += 1

    def _end_dispatch(self):
        self._dispatch_depth -= 1
        if self._dispatch_depth:
            return
        if self._closing_requested:
            self._closing_requested = False
            self._pending_unloads.clear()
            self.close()
            return
        pending = self._pending_unloads
        self._pending_unloads = set()
        for mod_id, _ in reversed(self._ordered[:]):
            if mod_id in pending:
                self.unload_mod(mod_id)

    def _retry_pending_cleanups(self):
        if self._pending_mod_cleanup or self._pending_archive_cleanup:
            python_gc.collect()
        mod_sources = set(self._pending_mod_cleanup.values())
        for mod_id, source in list(self._pending_mod_cleanup.items()):
            if self._cleanup_archive(source):
                self._pending_mod_cleanup.pop(mod_id, None)
        for source in list(self._pending_archive_cleanup - mod_sources):
            self._cleanup_archive(source)

    def _module_for_id(self, mod_id):
        module = self.loaded_mods.get(mod_id)
        if module is not None:
            return module
        return next((module for current_id, module in self._ordered
                     if current_id == mod_id and current_id not in self.failed_mods), None)

    def unload_mod(self, mod_id):
        mod_id = ForgeAPI._valid_id(mod_id)
        module = self._module_for_id(mod_id)
        if module is None and mod_id in self._pending_mod_cleanup:
            source = self._pending_mod_cleanup[mod_id]
            python_gc.collect()
            cleaned = self._cleanup_archive(source)
            if cleaned:
                self._pending_mod_cleanup.pop(mod_id, None)
            return cleaned
        if self._dispatch_depth:
            if module is not None:
                self._pending_unloads.update(self._dependent_closure(mod_id))
                return True
            return False
        if module is None:
            return False
        dependents = [
            dependent for dependent, dependencies in self._dependencies.items()
            if mod_id in dependencies and self._module_for_id(dependent) is not None
        ]
        dependents_cleaned = True
        for dependent in dependents:
            dependents_cleaned = self.unload_mod(dependent) and dependents_cleaned

        self._rollback_mod(mod_id)
        self.loaded_mods.pop(mod_id, None)
        self._mod_roots.pop(mod_id, None)
        self._dependencies.pop(mod_id, None)
        self._ordered = [item for item in self._ordered if item[0] != mod_id]
        cleaned = self._cleanup_module(module)
        if not cleaned:
            self._pending_mod_cleanup[mod_id] = module.__mynnkraft_source__
        else:
            self._pending_mod_cleanup.pop(mod_id, None)
        return cleaned and dependents_cleaned

    def _dependent_closure(self, mod_id):
        result = {mod_id}
        changed = True
        while changed:
            changed = False
            for dependent, dependencies in self._dependencies.items():
                if dependent not in result and any(item in result for item in dependencies):
                    result.add(dependent)
                    changed = True
        return result

    def close(self):
        if self._closed:
            return
        if self._dispatch_depth:
            self._closing_requested = True
            self._pending_unloads.update(
                mod_id for mod_id, _ in self._ordered
                if mod_id not in self.failed_mods
            )
            return
        cleanup_failed = False
        for mod_id in reversed([current_id for current_id, _ in self._ordered]):
            if self._module_for_id(mod_id) is not None:
                try:
                    self.unload_mod(mod_id)
                except Exception:
                    cleanup_failed = True
                    logging.exception("Failed unloading mod %s during shutdown", mod_id)
        python_gc.collect()
        self._retry_pending_cleanups()
        for source in list(self._archive_temp_dirs):
            cleanup_failed = not self._cleanup_archive(source) or cleanup_failed
        self._pending_mod_cleanup = {
            mod_id: source for mod_id, source in self._pending_mod_cleanup.items()
            if source in self._archive_temp_dirs
        }
        if not cleanup_failed and not self._archive_temp_dirs:
            self._closed = True
            atexit.unregister(self._atexit_callback)

    def get_asset_path(self, mod_id, relative_path):
        mod_id = ForgeAPI._valid_id(mod_id)
        root = self._mod_roots.get(mod_id)
        if root is None:
            raise KeyError(f"Unknown mod id: {mod_id}")
        relative_path = os.fspath(relative_path)
        if os.path.isabs(relative_path):
            raise ValueError("Mod asset path must be relative")
        root = os.path.realpath(root)
        target = os.path.realpath(os.path.join(root, relative_path))
        if os.path.commonpath((root, target)) != root:
            raise ValueError("Mod asset path escapes the mod root")
        if not os.path.exists(target):
            raise FileNotFoundError(target)
        return target

    def _import_mod(self, path):
        if path.lower().endswith(".mcpymod"):
            return self._import_archive(path)
        manifest_path = os.path.join(os.path.dirname(path), "mod.json")
        if os.path.basename(path) == "mod.py" and os.path.isfile(manifest_path):
            # Directory manifests are metadata-only until this point.  Reuse the
            # archive validator so loose and packaged mods share dependency and
            # identity semantics while retaining legacy non-package imports.
            if os.path.getsize(manifest_path) > self.MAX_MANIFEST_SIZE:
                raise ValueError("mod.json is too large")
            with open(manifest_path, "r", encoding="utf-8") as manifest_file:
                manifest = self._validate_manifest(json.load(manifest_file))
            if manifest["entry"] != "mod.py":
                raise ValueError("A discovered loose directory entry must be mod.py")
            return self._import_python(
                path, path, os.path.dirname(path), manifest=manifest, package=False,
            )
        return self._import_python(path, path, os.path.dirname(path), package=False)

    def _import_python(self, entry_path, source_path, root_path, manifest=None,
                       package=False):
        entry_path = os.path.realpath(entry_path)
        source_path = os.path.abspath(source_path)
        root_path = os.path.realpath(root_path)
        provisional = os.path.splitext(os.path.basename(source_path))[0]
        module_name = f"mynnkraft_mod_{provisional}_{uuid.uuid4().hex}"
        spec_options = ({"submodule_search_locations": [os.path.dirname(entry_path)]}
                        if package else {})
        spec = importlib.util.spec_from_file_location(module_name, entry_path,
                                                      **spec_options)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot create module spec for {source_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            if self.runtime is not None:
                self.runtime.validate_mod_source(source_path, entry_path)
            spec.loader.exec_module(module)
        except Exception:
            self._remove_module_namespace(module_name)
            raise
        if manifest is not None:
            module.MOD_INFO = {
                "id": manifest["id"],
                "version": manifest["version"],
                "dependencies": manifest["dependencies"],
            }
        module.__mynnkraft_source__ = source_path
        module.__mynnkraft_fallback_id__ = self._fallback_id(source_path)
        module.__mynnkraft_root__ = root_path
        module.__mynnkraft_module_name__ = module_name
        return module

    def _import_archive(self, archive_path):
        archive_path = os.path.abspath(archive_path)
        self._validate_archive_container(archive_path)
        temporary = tempfile.mkdtemp(prefix="mcpymod_")
        self._archive_temp_dirs[archive_path] = temporary
        try:
            with zipfile.ZipFile(archive_path) as archive:
                self._safe_extract(archive, temporary)
            manifest_path = os.path.join(temporary, "mod.json")
            if not os.path.isfile(manifest_path):
                raise ValueError("Archive must contain mod.json at its root")
            if os.path.getsize(manifest_path) > self.MAX_MANIFEST_SIZE:
                raise ValueError("mod.json is too large")
            with open(manifest_path, "r", encoding="utf-8") as manifest_file:
                raw_manifest = json.load(manifest_file)
            if isinstance(raw_manifest, dict) and "entry" not in raw_manifest:
                raw_manifest = dict(raw_manifest)
                raw_manifest["entry"] = ("mod.py" if os.path.isfile(
                    os.path.join(temporary, "mod.py")) else "__init__.py")
            manifest = self._validate_manifest(raw_manifest)
            entry_path = os.path.realpath(os.path.join(temporary, manifest["entry"]))
            root = os.path.realpath(temporary)
            if os.path.commonpath((root, entry_path)) != root:
                raise ValueError("Manifest entry escapes the archive root")
            if not os.path.isfile(entry_path):
                raise FileNotFoundError(f"Mod entry not found: {manifest['entry']}")
            module = self._import_python(entry_path, archive_path, root, manifest,
                                         package=True)
        except Exception as error:
            self._detach_exception(error)
            if not self._cleanup_archive(archive_path):
                self._pending_archive_cleanup.add(archive_path)
            raise
        return module

    def _validate_manifest(self, manifest):
        if not isinstance(manifest, dict):
            raise TypeError("mod.json must contain a JSON object")
        if not isinstance(manifest.get("id"), str):
            raise TypeError("mod.json id must be a string")
        if not isinstance(manifest.get("version"), str):
            raise TypeError("mod.json version must be a string")
        if "dependencies" not in manifest:
            raise ValueError("mod.json requires dependencies")
        if len(manifest["id"]) > self.MAX_ID_LENGTH:
            raise ValueError("mod.json id is too long")
        mod_id = ForgeAPI._valid_id(manifest["id"])
        version = manifest["version"].strip()
        if not version:
            raise ValueError("mod.json requires a non-empty version")
        if len(version) > self.MAX_VERSION_LENGTH:
            raise ValueError("mod.json version is too long")
        dependencies = manifest["dependencies"]
        if not isinstance(dependencies, list):
            raise TypeError("mod.json dependencies must be a list")
        if len(dependencies) > self.MAX_DEPENDENCIES:
            raise ValueError("mod.json has too many dependencies")
        if not all(isinstance(value, str) for value in dependencies):
            raise TypeError("mod.json dependency ids must be strings")
        if any(len(value) > self.MAX_ID_LENGTH for value in dependencies):
            raise ValueError("mod.json dependency id is too long")
        dependencies = [ForgeAPI._valid_id(value) for value in dependencies]
        entry = manifest.get("entry", "mod.py")
        if not isinstance(entry, str) or not entry.endswith(".py"):
            raise ValueError("mod.json entry must name a Python file")
        normalized = os.path.normpath(entry.replace("/", os.sep).replace("\\", os.sep))
        if os.path.isabs(normalized) or normalized == ".." or normalized.startswith(".." + os.sep):
            raise ValueError("mod.json entry must stay inside the archive")
        if os.path.dirname(normalized):
            raise ValueError("mod.json entry must be at the archive root")
        return {"id": mod_id, "version": version,
                "dependencies": dependencies, "entry": normalized}

    def _validate_archive_container(self, archive_path):
        archive_size = os.path.getsize(archive_path)
        if archive_size > self.MAX_ARCHIVE_BYTES:
            raise ValueError("Mod archive file is too large")
        tail_size = min(archive_size, 65557)
        with open(archive_path, "rb") as archive_file:
            archive_file.seek(archive_size - tail_size)
            tail = archive_file.read(tail_size)

        signature = b"PK\x05\x06"
        offset = tail.rfind(signature)
        record = None
        while offset >= 0:
            if offset + 22 <= len(tail):
                values = struct.unpack_from("<4s4H2LH", tail, offset)
                comment_length = values[-1]
                if archive_size - tail_size + offset + 22 + comment_length == archive_size:
                    record = values
                    break
            offset = tail.rfind(signature, 0, offset)
        if record is None:
            raise zipfile.BadZipFile("Missing ZIP end-of-central-directory record")

        _, disk, central_disk, disk_entries, total_entries, central_size, central_offset, _ = record
        if disk or central_disk or disk_entries != total_entries:
            raise ValueError("Multi-disk mod archives are not supported")
        if total_entries == 0xFFFF or central_size == 0xFFFFFFFF or central_offset == 0xFFFFFFFF:
            raise ValueError("ZIP64 mod archives are not supported")
        if total_entries > self.MAX_ARCHIVE_FILES:
            raise ValueError("Mod archive contains too many files")
        if central_size > self.MAX_CENTRAL_DIRECTORY_SIZE:
            raise ValueError("Mod archive central directory is too large")
        eocd_offset = archive_size - tail_size + offset
        if eocd_offset >= 20:
            with open(archive_path, "rb") as archive_file:
                archive_file.seek(eocd_offset - 20)
                if archive_file.read(4) == b"PK\x06\x07":
                    raise ValueError("ZIP64 mod archives are not supported")
        if central_offset + central_size > eocd_offset:
            raise zipfile.BadZipFile("Invalid ZIP central directory")

    def _safe_extract(self, archive, destination):
        infos = archive.infolist()
        if len(infos) > self.MAX_ARCHIVE_FILES:
            raise ValueError("Mod archive contains too many files")
        if sum(info.file_size for info in infos) > self.MAX_ARCHIVE_SIZE:
            raise ValueError("Mod archive is too large when extracted")

        destination = os.path.realpath(destination)
        seen = set()
        extracted_size = 0
        for info in infos:
            if self._has_zip64_extra(info.extra):
                raise ValueError("ZIP64 mod archives are not supported")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError(f"Unsupported ZIP compression: {info.compress_type}")
            if len(info.filename) > self.MAX_MEMBER_NAME:
                raise ValueError("Mod archive member name is too long")
            name = info.filename.replace("\\", "/")
            parts = [part for part in name.split("/") if part not in ("", ".")]
            if (not parts or name.startswith("/") or any(part == ".." for part in parts)
                    or any(":" in part or part.rstrip(" .") != part
                           or self._is_windows_reserved(part) for part in parts)):
                raise ValueError(f"Unsafe archive path: {info.filename}")
            key = "/".join(parts).lower()
            if key in seen:
                raise ValueError(f"Duplicate archive path: {info.filename}")
            seen.add(key)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError(f"Archive links are not allowed: {info.filename}")
            if info.flag_bits & 0x1:
                raise ValueError("Encrypted mod archives are not supported")
            if self._zip64_local_member(archive, info):
                raise ValueError("ZIP64 mod archives are not supported")

            target = os.path.realpath(os.path.join(destination, *parts))
            if os.path.commonpath((destination, target)) != destination:
                raise ValueError(f"Unsafe archive path: {info.filename}")
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(info) as source, open(target, "wb") as output:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    extracted_size += len(chunk)
                    if extracted_size > self.MAX_ARCHIVE_SIZE:
                        raise ValueError("Mod archive exceeded its extraction limit")
                    output.write(chunk)

    @staticmethod
    def _is_windows_reserved(component):
        is_reserved = getattr(os.path, "isreserved", None)
        if is_reserved is not None and is_reserved(component):
            return True
        if any(ord(character) < 32 or character in '<>"|?*' for character in component):
            return True
        stem = component.split(".", 1)[0].rstrip(" ").upper()
        return (stem in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
                or stem in {f"COM{index}" for index in range(1, 10)}
                or stem in {f"LPT{index}" for index in range(1, 10)}
                or stem in {f"COM{index}" for index in "¹²³"}
                or stem in {f"LPT{index}" for index in "¹²³"})

    @staticmethod
    def _zip64_local_member(archive, info):
        current = archive.fp.tell()
        try:
            archive.fp.seek(info.header_offset)
            header = archive.fp.read(30)
            if len(header) != 30 or header[:4] != b"PK\x03\x04":
                raise zipfile.BadZipFile(f"Invalid local header: {info.filename}")
            values = struct.unpack("<4s5H3L2H", header)
            compressed_size, file_size = values[7], values[8]
            name_length, extra_length = values[9], values[10]
            archive.fp.seek(name_length, os.SEEK_CUR)
            extra = archive.fp.read(extra_length)
            return (ModLoader._has_zip64_extra(extra)
                    or compressed_size == 0xFFFFFFFF or file_size == 0xFFFFFFFF)
        finally:
            archive.fp.seek(current)

    @staticmethod
    def _has_zip64_extra(extra):
        offset = 0
        while offset + 4 <= len(extra):
            field_id, field_size = struct.unpack_from("<HH", extra, offset)
            if field_id == 0x0001:
                return True
            offset += 4 + field_size
        return False

    def _prepare(self):
        if self._prepared:
            return
        modules = []
        for path in self.discover():
            if self.source_filter is not None and not self.source_filter(path):
                continue
            try:
                modules.append(self._import_mod(path))
            except Exception as error:
                diagnostic = traceback.format_exc()
                self.failed_mods[path] = self._detach_exception(error)
                logging.error("Failed loading mod %s\n%s", path, diagnostic)
        self._ordered, self._dependencies = self._dependency_order(modules)
        valid_modules = {module for _, module in self._ordered}
        for module in modules:
            if module not in valid_modules:
                self._cleanup_module(module)
        self._mod_roots = {
            mod_id: module.__mynnkraft_root__ for mod_id, module in self._ordered
        }
        self._prepared = True

    def _run_phase(self, phase):
        if phase in self._completed_phases:
            return
        self._begin_dispatch()
        try:
            modules = self._ordered[:]
            for index, (mod_id, module) in enumerate(modules):
                if self.runtime is not None:
                    self.runtime.on_mod_progress(phase, mod_id, index, len(modules))
                self._run_phase_for_mod(phase, mod_id, module)
        finally:
            module = None
            self._completed_phases.add(phase)
            self._end_dispatch()

    def _run_phase_for_mod(self, phase, mod_id, module):
        if mod_id in self.failed_mods or mod_id in self._pending_unloads:
            return False
        failed_dependency = next(
            (dependency for dependency in self._dependencies.get(mod_id, ())
             if dependency in self.failed_mods), None
        )
        if failed_dependency is not None:
            self._mark_failed(mod_id, RuntimeError(
                f"Dependency {failed_dependency} failed"
            ))
            return False
        hook = getattr(module, phase, None)
        if hook is None:
            return True
        self.current_mod = mod_id
        try:
            if self.runtime is not None:
                self.runtime.invoke_hook(mod_id, phase, hook, self.api)
            else:
                hook(self.api)
            self.events.post(f"mod_{phase}", mod_id=mod_id, module=module)
            return True
        except Exception as error:
            diagnostic = traceback.format_exc()
            self._mark_failed(mod_id, error)
            logging.error("Mod %s failed during %s\n%s",
                          mod_id, phase, diagnostic)
            return False
        finally:
            self.current_mod = None
            hook = None

    def _mark_failed(self, mod_id, error):
        if mod_id in self.failed_mods:
            return
        self.failed_mods[mod_id] = self._detach_exception(error)
        for dependent, dependencies in list(self._dependencies.items()):
            if mod_id in dependencies:
                self._mark_failed(
                    dependent, RuntimeError(f"Dependency {mod_id} failed")
                )
        module = next((module for current_id, module in self._ordered
                       if current_id == mod_id), None)
        self._rollback_mod(mod_id)
        self._mod_roots.pop(mod_id, None)
        if module is not None:
            cleaned = self._cleanup_module(module)
            if not cleaned:
                self._pending_mod_cleanup[mod_id] = module.__mynnkraft_source__
        self.loaded_mods.pop(mod_id, None)
        self._dependencies.pop(mod_id, None)
        self._ordered = [item for item in self._ordered if item[0] != mod_id]

    def _rollback_mod(self, mod_id):
        self.events.remove_owner(mod_id)
        for undo in reversed(self._undo_actions.pop(mod_id, ())):
            try:
                undo()
            except Exception:
                logging.exception("Failed rolling back mod %s", mod_id)

    def _cleanup_module(self, module):
        module_name = getattr(module, "__mynnkraft_module_name__", module.__name__)
        self._remove_module_namespace(module_name)
        source = getattr(module, "__mynnkraft_source__", "")
        cleaned = self._cleanup_archive(source)
        if not cleaned:
            self._pending_archive_cleanup.add(source)
        return cleaned

    def _cleanup_archive(self, source):
        path = self._archive_temp_dirs.get(source)
        if path is None:
            self._pending_archive_cleanup.discard(source)
            return True
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            pass
        except Exception:
            logging.exception("Failed deleting extracted mod %s", source)
            return False
        self._archive_temp_dirs.pop(source, None)
        self._pending_archive_cleanup.discard(source)
        return True

    @staticmethod
    def _detach_exception(error):
        pending = [error]
        seen = set()
        while pending:
            current = pending.pop()
            if id(current) in seen:
                continue
            seen.add(id(current))
            error_traceback = current.__traceback__
            if error_traceback is not None:
                traceback.clear_frames(error_traceback)
                current.__traceback__ = None
            if current.__cause__ is not None:
                pending.append(current.__cause__)
            if current.__context__ is not None:
                pending.append(current.__context__)
            pending.extend(getattr(current, "exceptions", ()))
        return ModLoader._copy_exception(error)

    @staticmethod
    def _copy_exception(error, seen=None):
        if seen is None:
            seen = {}
        if id(error) in seen:
            return seen[id(error)] or RuntimeError("cyclic exception reference")
        seen[id(error)] = None
        try:
            message = str(error)
        except Exception:
            message = type(error).__name__
        children = getattr(error, "exceptions", None)
        try:
            if children is not None:
                copied = BaseExceptionGroup(message, [
                    ModLoader._copy_exception(child, seen) for child in children
                ])
            else:
                exception_type = type(error) if type(error).__module__ == "builtins" else RuntimeError
                copied = exception_type(message)
        except Exception:
            copied = RuntimeError(f"{type(error).__name__}: {message}")
        seen[id(error)] = copied
        if error.__cause__ is not None:
            copied.__cause__ = ModLoader._copy_exception(error.__cause__, seen)
        if error.__context__ is not None:
            copied.__context__ = ModLoader._copy_exception(error.__context__, seen)
        copied.__suppress_context__ = error.__suppress_context__
        return copied

    @staticmethod
    def _remove_module_namespace(module_name):
        for imported_name in list(sys.modules):
            if imported_name == module_name or imported_name.startswith(module_name + "."):
                sys.modules.pop(imported_name, None)

    def _record_undo(self, callback):
        if self.current_mod is not None:
            self._undo_actions[self.current_mod].append(callback)

    def _record_mapping_change(self, mapping, key):
        if self.current_mod is None:
            return
        if key in mapping:
            raise ValueError(f"Registry id already exists: {key}")

        def undo():
            mapping.pop(key, None)

        self._record_undo(undo)

    def _refresh_loaded_mods(self):
        self.loaded_mods = {
            mod_id: module for mod_id, module in self._ordered
            if mod_id not in self.failed_mods
        }

    @staticmethod
    def _fallback_id(path):
        filename = os.path.basename(path)
        raw = (os.path.basename(os.path.dirname(path))
               if filename == "mod.py" else os.path.splitext(filename)[0])
        normalized = "".join(
            character if character.isalnum() or character in "_-" else "_"
            for character in raw.lower()
        ).strip("_-")
        return normalized or "unnamed_mod"

    def _dependency_order(self, modules):
        grouped = defaultdict(list)
        dependencies = {}
        for module in modules:
            source = module.__mynnkraft_source__
            try:
                info = getattr(module, "MOD_INFO", {})
                if not isinstance(info, dict):
                    raise TypeError("MOD_INFO must be a dictionary")
                mod_id = ForgeAPI._valid_id(
                    info.get("id", module.__mynnkraft_fallback_id__)
                )
                raw_dependencies = info.get("dependencies", ())
                if isinstance(raw_dependencies, str):
                    raw_dependencies = (raw_dependencies,)
                dependencies[mod_id] = tuple(
                    ForgeAPI._valid_id(dependency) for dependency in raw_dependencies
                )
                grouped[mod_id].append(module)
            except Exception as error:
                self.failed_mods[source] = self._detach_exception(error)

        by_id = {}
        for mod_id, candidates in grouped.items():
            if len(candidates) > 1:
                error = ValueError(f"Duplicate mod id: {mod_id}")
                self.failed_mods[mod_id] = error
                for module in candidates:
                    self.failed_mods[module.__mynnkraft_source__] = error
            else:
                by_id[mod_id] = candidates[0]

        ordered = []
        state = {}
        stack = []

        def visit(mod_id):
            if mod_id in self.failed_mods:
                return False
            if state.get(mod_id) == 2:
                return True
            if state.get(mod_id) == 1:
                cycle = stack[stack.index(mod_id):]
                for member in cycle:
                    self.failed_mods[member] = ValueError(
                        f"Circular mod dependency involving {', '.join(cycle)}"
                    )
                return False

            state[mod_id] = 1
            stack.append(mod_id)
            valid = True
            for dependency in dependencies.get(mod_id, ()):
                if dependency not in by_id:
                    self.failed_mods[mod_id] = ValueError(
                        f"Mod {mod_id} requires missing mod {dependency}"
                    )
                    valid = False
                    break
                if not visit(dependency):
                    self.failed_mods.setdefault(
                        mod_id, RuntimeError(f"Dependency {dependency} failed")
                    )
                    valid = False
                    break
            stack.pop()
            state[mod_id] = 2
            if valid and mod_id not in self.failed_mods:
                ordered.append((mod_id, by_id[mod_id]))
                return True
            return False

        for mod_id in sorted(by_id):
            visit(mod_id)
        valid_dependencies = {
            mod_id: dependencies.get(mod_id, ()) for mod_id, _ in ordered
        }
        return ordered, valid_dependencies
