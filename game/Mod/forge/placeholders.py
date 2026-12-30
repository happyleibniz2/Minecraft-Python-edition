"""Placeholder text registry for the mod API.

A native, dependency-free port of the core of ``eu.pb4``'s Placeholder API:
named handler callables are resolved against ``%name%`` tags embedded in a
template string.  The original's rich text-node/styling parser machinery is
out of scope for this engine; what is recreated is the part other mods
actually build on — register a named provider, then substitute ``%name%``
anywhere dynamic text is shown.

Design notes (mirroring :mod:`game.Mod.forge.content_api`):

* **Owner-tracked** — every registration records an undo on the loader, so
  unloading or failing a mod removes exactly the placeholders it declared.
* **Headless** — imports nothing from Pyglet/OpenGL, so the strict zero-window
  suite can exercise it directly.
* **Defensive** — a handler that raises, or returns ``None``, is treated as
  "no value"; the tag is then left verbatim or blanked according to the
  registry's ``strict`` mode.

A handler is ``handler(context, argument) -> str | None``.  ``context`` is
whatever the resolving caller passes (typically the game scene); ``argument``
is reserved for future argument-aware placeholders and is ``None`` for the
simple ``%name%`` form.
"""

import logging
import re

#: ``%some_name%`` — names are alphanumerics plus ``_`` and ``-``.
_TAG = re.compile(r"%([A-Za-z0-9_-]+)%")


class PlaceholderRegistry:
    """Registry of named ``%name%`` placeholder handlers.

    ``enabled``, ``strict`` and ``log_errors`` are resolution-behaviour flags
    the Placeholder mod drives from its persisted config; the defaults keep
    resolution safe and lossless even with no mod loaded.
    """

    def __init__(self, loader=None):
        self.loader = loader
        self.enabled = True
        self.strict = False
        self.log_errors = False
        self._handlers = {}   # name -> (handler, owner)
        self._by_owner = {}   # owner -> {name, ...}

    @staticmethod
    def normalize(name):
        name = str(name).strip().lower()
        if not name or not all(character.isalnum() or character in "_-"
                               for character in name):
            raise ValueError(f"Invalid placeholder name: {name!r}")
        return name

    # -- registration ------------------------------------------------------
    def register(self, name, handler, owner=None):
        """Store ``handler`` under ``name``; undo removes it on unload."""
        name = self.normalize(name)
        if not callable(handler):
            raise ValueError("Placeholder handler must be callable")
        previous = self._handlers.get(name)
        self._handlers[name] = (handler, owner)
        if owner:
            self._by_owner.setdefault(owner, set()).add(name)
        if self.loader is not None and owner:
            self.loader._record_undo(
                lambda name=name, previous=previous, owner=owner:
                self._restore(name, previous, owner))
        if self.loader is not None:
            self.loader.events.post("placeholder_registered", name=name, owner=owner)
        return name

    def _restore(self, name, previous, owner):
        if previous is None:
            self._handlers.pop(name, None)
        else:
            self._handlers[name] = previous
        owned = self._by_owner.get(owner)
        if owned is not None:
            owned.discard(name)

    def remove_owner(self, owner):
        for name in list(self._by_owner.get(owner, ())):
            entry = self._handlers.get(name)
            if entry is not None and entry[1] == owner:
                self._handlers.pop(name, None)
        self._by_owner.pop(owner, None)

    # -- queries -----------------------------------------------------------
    def get(self, name):
        try:
            entry = self._handlers.get(self.normalize(name))
        except ValueError:
            return None
        return entry[0] if entry else None

    def names(self):
        return sorted(self._handlers)

    def count(self):
        return len(self._handlers)

    def owners(self):
        return {owner: len(names) for owner, names in self._by_owner.items() if names}

    # -- resolution --------------------------------------------------------
    def resolve(self, template, context=None):
        """Substitute every ``%name%`` tag in ``template``.

        Returns ``template`` unchanged when the registry is disabled or the
        text contains no tags.  Unknown names, handlers that raise, and
        handlers returning ``None`` are left verbatim (``strict`` off) or
        replaced with the empty string (``strict`` on).
        """
        if template is None or not self.enabled:
            return template
        text = str(template)
        if "%" not in text:
            return text

        def replace(match):
            raw = match.group(1)
            entry = self._handlers.get(raw.lower())
            if entry is None:
                return "" if self.strict else match.group(0)
            try:
                value = entry[0](context, None)
            except Exception:
                if self.log_errors:
                    logging.exception("Placeholder '%%s%%' handler failed", raw)
                value = None
            if value is None:
                return "" if self.strict else match.group(0)
            return str(value)

        return _TAG.sub(replace, text)


__all__ = ["PlaceholderRegistry"]