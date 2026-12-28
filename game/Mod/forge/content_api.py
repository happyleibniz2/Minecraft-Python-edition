"""Declarative content/element registry for the mod API.

This module is the data layer behind :meth:`ForgeAPI.register_element`.  It lets
a mod declare a wide range of game content — blocks, items, entities, biomes,
enchantments, recipes, dimensions, commands, advancements and more — through one
uniform, schema-validated, owner-tracked and rollback-safe registration surface.

Design goals:

* **Widespread** — every element kind MCreator-style modders expect is a first
  class registration target with its own validated schema.
* **Safe** — registrations record an undo action on the loader so a failing or
  unloaded mod has every element removed, exactly like ``register_block``.
* **Interoperable** — registrations fire ``element_registered`` and are queryable
  by id, kind or owner so other mods (and the engine) can react to them.
* **Headless** — this module imports nothing from Pyglet/OpenGL, so the strict
  zero-window test suite can exercise it directly.

The registry stores *declarations*; it does not itself render or simulate them.
Kinds that already have deep engine integration (``block``, ``item``,
``living_entity``, ``command``) are additionally wired into the engine by
:mod:`game.Mod.forge.mod_loader`; the rest are data + events that other mods and
future engine systems can build on.
"""

from collections import defaultdict


# ---------------------------------------------------------------------------
# Element kinds
# ---------------------------------------------------------------------------

#: Every registration target exposed by :meth:`ForgeAPI.register_element`.
ELEMENT_KINDS = frozenset({
    "advancement",
    "armor",
    "armor_trim",
    "attribute",
    "banner_pattern",
    "biome",
    "block",
    "command",
    "creative_tab",
    "custom_element",
    "damage_type",
    "dimension",
    "enchantment",
    "feature",
    "fluid",
    "function",
    "gui",
    "game_rule",
    "item",
    "item_extension",
    "key_binding",
    "living_entity",
    "loot_table",
    "overlay",
    "painting",
    "particle",
    "plant",
    "potion_effect",
    "potion_item",
    "procedure",
    "projectile",
    "recipe",
    "special_entity",
    "structure",
    "tool",
    "villager_profession",
    "villager_trade",
})

#: Friendly aliases accepted by :func:`normalize_kind`.
KIND_ALIASES = {
    "entity": "living_entity",
    "mobs": "living_entity",
    "enchant": "enchantment",
    "bioom": "biome",
    "dim": "dimension",
    "cmd": "command",
}


def normalize_kind(kind):
    """Return the canonical kind id, raising :class:`ValueError` if unknown."""
    if not isinstance(kind, str):
        raise ValueError(f"Element kind must be a string, got {type(kind).__name__}")
    value = kind.strip().lower().replace(" ", "_").replace("-", "_")
    value = KIND_ALIASES.get(value, value)
    if value not in ELEMENT_KINDS:
        raise ValueError(
            f"Unknown element kind {kind!r}. Valid kinds: {', '.join(sorted(ELEMENT_KINDS))}"
        )
    return value


# ---------------------------------------------------------------------------
# Schema validation
# ---------------------------------------------------------------------------

def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


_TYPE_CHECKS = {
    "str": lambda value: isinstance(value, str),
    "int": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "float": lambda value: isinstance(value, float),
    "number": _is_number,
    "bool": lambda value: isinstance(value, bool),
    "list": lambda value: isinstance(value, (list, tuple)),
    "dict": lambda value: isinstance(value, dict),
    "callable": lambda value: callable(value),
    "any": lambda value: True,
}


class ElementSchema:
    """Field requirements for one element kind.

    ``required`` names must be present.  ``fields`` maps a field name to a type
    tag (``str``/``int``/``float``/``number``/``bool``/``list``/``dict``/
    ``callable``/``any``); a present field is type-checked when it has a tag.
    ``callables`` names must hold a callable when present.  Unknown fields are
    preserved untouched so the schema never blocks forward-compatible data.
    """

    __slots__ = ("required", "fields", "callables")

    def __init__(self, required=(), fields=None, callables=()):
        self.required = tuple(required)
        self.fields = dict(fields or {})
        self.callables = frozenset(callables)
        for name, tag in self.fields.items():
            if tag not in _TYPE_CHECKS:
                raise ValueError(f"Unknown type tag {tag!r} for field {name!r}")

    def validate(self, fields):
        """Validate ``fields`` and return a cleaned shallow copy.

        Raises :class:`ValueError` with a precise message on any problem so a
        mod author sees exactly what is wrong during development.
        """
        if not isinstance(fields, dict):
            raise ValueError("Element fields must be a dictionary of name -> value")
        for name in self.required:
            if name not in fields:
                raise ValueError(f"Missing required field {name!r}")
        for name, tag in self.fields.items():
            if name in fields and not _TYPE_CHECKS[tag](fields[name]):
                raise ValueError(
                    f"Field {name!r} must be of type {tag!r}, "
                    f"got {type(fields[name]).__name__}"
                )
        for name in self.callables:
            if name in fields and not callable(fields[name]):
                raise ValueError(f"Field {name!r} must be callable")
        return dict(fields)


def _schema(required=(), fields=None, callables=()):
    return ElementSchema(required, fields, callables)


#: Per-kind validation schemas.  Required fields are deliberately minimal; most
#: content is optional metadata that other mods or engine systems consume.
SCHEMAS = {
    "advancement": _schema(("display",), {
        "description": "str", "parent": "str", "criteria": "list",
        "reward": "any", "background": "str", "x": "number", "y": "number",
        "silent": "bool",
    }),
    "armor": _schema(("slot",), {
        "slot": "str", "armor_point": "number", "toughness": "number",
        "knockback_resistance": "number", "material": "str",
    }),
    "armor_trim": _schema(("material",), {
        "material": "str", "pattern": "str", "show_pattern": "bool",
    }),
    "attribute": _schema((), {
        "name": "str", "value": "number", "operation": "any",
        "min": "number", "max": "number", "synthetic": "any",
    }),
    "banner_pattern": _schema(("pattern",), {
        "pattern": "any", "base": "str", "alias": "str",
    }),
    "biome": _schema((), {
        "temperature": "number", "precipitation": "number", "surface": "list",
        "sub_surface": "list", "features": "list", "spawns": "list",
        "effects": "any", "height": "number", "downfall": "number",
    }),
    "block": _schema(("textures",), {
        "textures": "any", "block_type": "str", "hardness": "number",
        "light": "int", "tickable": "bool",
    }),
    "command": _schema(("handler",), {
        "handler": "callable", "description": "str", "aliases": "list",
        "permission": "str",
    }, callables=("handler",)),
    "creative_tab": _schema(("label",), {
        "label": "str", "icon": "any", "items": "list", "background": "any",
    }),
    "custom_element": _schema((), {
        "label": "str", "payload": "any", "category": "str",
    }),
    "damage_type": _schema((), {
        "exhaustion": "number", "scaling": "any", "effects": "list",
        "message": "str",
    }),
    "dimension": _schema((), {
        "generator": "any", "ambient_light": "number", "effects": "any",
        "portal": "any", "height": "number", "fixed_time": "any",
    }),
    "enchantment": _schema(("max_level",), {
        "max_level": "int", "min_level": "int", "weight": "int", "type": "str",
        "compatible": "list", "value": "number",
    }),
    "feature": _schema((), {
        "processor": "any", "placement": "any", "projection": "any",
        "step": "str",
    }),
    "fluid": _schema((), {
        "texture": "any", "level": "int", "viscosity": "number",
        "density": "number", "gaseous": "bool",
    }),
    "function": _schema(("body",), {"body": "any", "description": "str"}),
    "gui": _schema((), {
        "texture": "any", "cells": "list", "width": "int", "height": "int",
        "transparent": "bool", "title": "str",
    }),
    "game_rule": _schema(("value",), {
        "name": "str", "value": "any", "range": "any", "category": "str",
    }),
    "item": _schema(("texture",), {
        "texture": "any", "stack_size": "int", "food": "any", "tool": "any",
    }),
    "item_extension": _schema(("target",), {
        "target": "str", "data": "any", "max_damage": "int",
    }),
    "key_binding": _schema(("key", "action"), {
        "key": "any", "action": "str", "category": "str", "default": "any",
    }),
    "living_entity": _schema((), {
        "health": "number", "speed": "number", "armor": "number",
        "attack": "number", "factory": "callable", "follow_range": "number",
        "fire_immune": "bool",
    }, callables=("factory",)),
    "loot_table": _schema(("pools",), {
        "pools": "list", "rolls": "any",
    }),
    "overlay": _schema((), {
        "texture": "any", "position": "any", "priority": "int", "scale": "any",
    }),
    "painting": _schema((), {
        "width": "int", "height": "int", "motif": "str", "variant": "int",
    }),
    "particle": _schema((), {
        "texture": "any", "count": "int", "lifetime": "number",
        "speed": "number", "gravity": "number",
    }),
    "plant": _schema((), {
        "growable": "bool", "texture": "any", "biome": "str",
        "max_height": "int", "suspend": "bool",
    }),
    "potion_effect": _schema((), {
        "id": "str", "duration": "int", "amplifier": "int", "good": "bool",
        "color": "int", "instant": "bool",
    }),
    "potion_item": _schema(("effect",), {
        "effect": "str", "duration": "int", "amplifier": "int",
    }),
    "procedure": _schema(("body",), {
        "body": "any", "return_type": "str",
    }),
    "projectile": _schema((), {
        "damage": "number", "speed": "number", "entity": "str",
        "gravity": "number", "fire": "bool",
    }),
    "recipe": _schema(("result",), {
        "result": "str", "count": "int", "shape": "list", "key": "dict",
        "ingredients": "list", "category": "str",
    }),
    "special_entity": _schema((), {
        "entity_id": "str", "data": "any", "size": "any",
    }),
    "structure": _schema((), {
        "template": "any", "size": "any", "rarity": "int", "spacing": "int",
        "separation": "int", "processors": "list", "salt": "int",
    }),
    # NOTE: the tool family field is ``tool_kind`` (not ``kind``) because
    # ``kind`` is the reserved element-kind parameter of register_element.
    "tool": _schema(("tool_kind", "tier"), {
        "tool_kind": "str", "tier": "str", "damage": "number",
        "durability": "int", "enchantment": "list", "efficiency": "number",
        "attack_speed": "number",
    }),
    "villager_profession": _schema((), {
        "name": "str", "trades": "list", "robe_color": "any",
    }),
    "villager_trade": _schema(("profession", "input", "output"), {
        "profession": "str", "input": "str", "output": "str", "count": "int",
        "max_uses": "int", "price": "number",
    }),
}

assert set(SCHEMAS) == set(ELEMENT_KINDS), "every kind needs a schema"


def schema_for(kind):
    return SCHEMAS[normalize_kind(kind)]


# ---------------------------------------------------------------------------
# Records and registry
# ---------------------------------------------------------------------------

class ElementRecord:
    """One immutable-ish registration: its kind, id, owner and declared fields."""

    __slots__ = ("kind", "element_id", "owner", "fields")

    def __init__(self, kind, element_id, owner, fields):
        self.kind = kind
        self.element_id = element_id
        self.owner = owner
        self.fields = fields

    def get(self, name, default=None):
        return self.fields.get(name, default)

    def __repr__(self):
        return (f"ElementRecord(kind={self.kind!r}, id={self.element_id!r}, "
                f"owner={self.owner!r})")


class ContentRegistry:
    """Owner-tracked, rollback-safe store of declared content elements.

    The registry is owned by a :class:`~game.Mod.forge.mod_loader.ModLoader`.
    Every ``register`` call records an undo action on the loader, so unloading
    or failing a mod removes exactly its elements.  Registrations are indexed
    by ``(kind, element_id)``, by kind, and by owner for fast queries.
    """

    def __init__(self, loader=None):
        self.loader = loader
        self._records = {}                    # (kind, id) -> ElementRecord
        self._by_kind = defaultdict(dict)     # kind -> {id: record}
        self._by_owner = defaultdict(dict)    # owner -> {(kind, id): record}

    # -- registration ------------------------------------------------------
    def register(self, kind, element_id, owner, fields):
        """Validate and store one element; fire ``element_registered``."""
        kind = normalize_kind(kind)
        schema = schema_for(kind)
        cleaned = schema.validate(fields)
        element_id = _valid_id(element_id)
        key = (kind, element_id)
        if key in self._records:
            raise ValueError(f"{kind} id already registered: {element_id!r}")
        record = ElementRecord(kind, element_id, owner, cleaned)
        self._records[key] = record
        self._by_kind[kind][element_id] = record
        if owner:
            self._by_owner[owner][key] = record
        if self.loader is not None and owner:
            self.loader._record_undo(lambda key=key: self._remove(key))
        if self.loader is not None:
            self.loader.events.post(
                "element_registered", kind=kind, element_id=element_id,
                owner=owner, element=record,
            )
        return record

    def _remove(self, key):
        record = self._records.pop(key, None)
        if record is None:
            return None
        self._by_kind.get(record.kind, {}).pop(record.element_id, None)
        if record.owner:
            self._by_owner.get(record.owner, {}).pop(key, None)
        if not self._by_kind.get(record.kind):
            self._by_kind.pop(record.kind, None)
        return record

    def remove(self, kind, element_id):
        """Explicitly drop one registration (also used by tests/tooling)."""
        return self._remove((normalize_kind(kind), _valid_id(element_id)))

    # -- queries -----------------------------------------------------------
    def find(self, kind, element_id):
        return self._by_kind.get(normalize_kind(kind), {}).get(_valid_id(element_id))

    def by_kind(self, kind):
        return dict(self._by_kind.get(normalize_kind(kind), {}))

    def by_owner(self, owner):
        return dict(self._by_owner.get(owner, {}))

    def all(self):
        return dict(self._records)

    def kinds(self):
        return sorted(self._by_kind)

    def count(self, kind=None):
        if kind is None:
            return len(self._records)
        return len(self._by_kind.get(normalize_kind(kind), {}))

    def owner_count(self):
        return {owner: len(records) for owner, records in self._by_owner.items()}


def _valid_id(value):
    value = str(value).strip().lower()
    if not value or not all(character.isalnum() or character in "_-" for character in value):
        raise ValueError(f"Invalid element id: {value!r}")
    return value


__all__ = [
    "ELEMENT_KINDS", "KIND_ALIASES", "SCHEMAS", "ContentRegistry",
    "ElementRecord", "ElementSchema", "normalize_kind", "schema_for",
]