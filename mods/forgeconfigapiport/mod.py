"""Forge Config API Port — native adaptation of Fuzs's ForgeConfigAPIPort.

The original ports Forge's config ecosystem (``ModConfigSpec``, the config
registry, config screens and network sync) to Fabric.  This engine already
owns the persistence half — per-mod settings with typed specs, ranges,
choices, a config menu and change events — so this adaptation provides the
*authoring* half: the Forge-style ``ModConfigSpec.Builder`` surface, backed
by the engine's persisted settings.

Dependent mods declare ``"dependencies": ["forgeconfigapiport"]`` and build
their spec inside ``pre_init``::

    def pre_init(api):
        port = api.get_service('forgeconfigapiport')()
        builder = port.builder(api)          # the calling mod's own ModAPI
        FLAG  = builder.comment('Master flag.').define('category.flag', True)
        SPEED = builder.defineInRange('category.speed', 1.0, 0.5, 4.0)
        MODE  = builder.defineEnum('category.mode', 'fast', 'fast', 'slow')
        SPEC  = builder.build()
        SPEC.on_change(lambda key, value: print(key, value))

``builder(api)`` takes the *calling* mod's ModAPI — the engine scopes
``register_setting``/``get_setting``/``set_setting`` to that mod and needs
no permission grant, so a spec's options are owned (and menued) by the mod
that declares them.  (Forge's ``Builder()`` needs no argument because its
world has no mod sandbox; this is the native equivalent.)

Every ``define*`` registers a real engine setting (visible in the mod's
config menu, persisted across restarts, range-clamped and choice-validated
by the engine).  ``ConfigValue.get()/set()`` read and write it,
``SPEC.on_change(cb)`` subscribes to changes (the native counterpart of
ModConfigEvents), and ``SPEC.save()/load()`` are explicit no-ops kept for
API fidelity — the engine persists every ``set`` and reads values live.

Mapping to the original (also in README.md):
* ``ModConfigSpec``/``Builder``  -> :class:`ModConfigSpec` and its Builder
* ``ConfigValue<T>``             -> :class:`ConfigValue`
* ConfigRegistry + ConfigWatcher -> the engine's ``mod_manager.json``
  persistence and ``mod_setting_changed`` events
* Config screens (ModMenu)       -> the engine's per-mod config menu
* ``ModConfigEvents``            -> ``SPEC.on_change`` / ``mod_setting_changed``
* Network config sync            -> not applicable (single-player local saves)
"""

MOD_ID = "forgeconfigapiport"


class ConfigValue:
    """One typed entry of a built spec (Forge's ``ConfigValue<T>``).

    Values live in the engine's persisted settings, owned by the mod that
    built the spec; reads and writes go through that mod's ModAPI, so
    changes are visible to the config menu and other mods immediately.
    """

    def __init__(self, api, key, kind, default,
                 minimum=None, maximum=None, choices=None, enum_type=None):
        self.api = api
        self.key = key
        self.kind = kind
        self.default = default
        self.minimum = minimum
        self.maximum = maximum
        self.choices = choices
        self.enum_type = enum_type

    def get(self):
        value = self.api.get_setting(self.key, self.default)
        if self.enum_type is not None:
            try:
                return self.enum_type[value]      # settings store names
            except (KeyError, TypeError):
                return self.enum_type[self.default]
        return value

    def set(self, value):
        if self.enum_type is not None and hasattr(value, "name"):
            value = value.name          # the engine persists enum names
        return self.api.set_setting(self.key, value)

    def save(self):
        # The engine persists every set; kept for Forge API fidelity.
        return None


class ModConfigSpec:
    """A built spec: its registered values plus save/load/change hooks."""

    def __init__(self, api, values):
        self.api = api
        self.values = tuple(values)

    def isLoaded(self):
        # Engine settings load with the mod manager, before any mod hook.
        return True

    def save(self):
        # Values persist on every set; nothing to flush.
        return None

    def load(self):
        # Values are read live from the manager; nothing to reload.
        return None

    def on_change(self, callback):
        """Call ``callback(key, value)`` whenever one of this spec's keys
        changes — the native counterpart of the original's ModConfigEvents.

        Backed by ``mod_setting_changed``; changes are matched by key (the
        engine namespaces settings per mod, so give your keys a distinctive
        prefix when sharing names with other mods).
        """
        keys = {value.key for value in self.values}

        def handler(mod_id, key, value):
            if key in keys:
                callback(key, value)

        self.api.subscribe("mod_setting_changed", handler)
        return handler

    class Builder:
        """Forge-style spec builder; every ``define*`` registers one engine
        setting owned by the mod whose ModAPI was passed to :meth:`build`'s
        port (the calling mod)."""

        def __init__(self, api):
            self.api = api
            self._prefix = ()
            self._comments = []
            self._values = []

        # -- structure ------------------------------------------------------
        def comment(self, *comments):
            """Attach documentation to the next define (Forge parity)."""
            self._comments.extend(str(comment) for comment in comments)
            return self

        def push(self, *path):
            """Nest subsequent keys under ``path`` (Forge's push/pop)."""
            self._prefix += self._parts(path)
            return self

        def pop(self):
            if self._prefix:
                self._prefix = self._prefix[:-1]
            return self

        @staticmethod
        def _parts(path):
            if isinstance(path, (list, tuple)):
                return tuple(str(part) for part in path)
            return (str(path),)

        def _key(self, path):
            return ".".join(self._prefix + self._parts(path))

        def _label(self, key):
            # Forge comments become the config-menu label when present.
            for comment in self._comments:
                if comment.strip():
                    return comment.strip()
            return key

        def _define(self, path, kind, default, minimum=None, maximum=None,
                    choices=None, enum_type=None):
            key = self._key(path)
            label = self._label(key)
            self.api.register_setting(key, label, kind, default,
                                      choices=choices, minimum=minimum,
                                      maximum=maximum)
            value = ConfigValue(self.api, key, kind, default,
                                minimum=minimum, maximum=maximum,
                                choices=choices, enum_type=enum_type)
            self._values.append(value)
            self._comments = []
            return value

        # -- value types (Forge's Builder surface) ---------------------------
        def define(self, path, default):
            return self.defineBoolean(path, default)

        def defineBoolean(self, path, default):
            return self._define(path, "bool", bool(default))

        def defineInt(self, path, default, minimum=None, maximum=None):
            return self._define(path, "int", int(default),
                                minimum=minimum, maximum=maximum)

        def defineDouble(self, path, default, minimum=None, maximum=None):
            return self._define(path, "float", float(default),
                                minimum=minimum, maximum=maximum)

        def defineFloat(self, path, default, minimum=None, maximum=None):
            return self.defineDouble(path, default, minimum, maximum)

        def defineString(self, path, default):
            return self._define(path, "str", str(default))

        def defineInRange(self, path, default, minimum, maximum):
            # Forge dispatches on the default's numeric type.
            if isinstance(default, bool):
                raise ValueError("defineInRange does not accept booleans")
            if isinstance(default, int):
                return self.defineInt(path, default, minimum, maximum)
            return self.defineDouble(path, default, minimum, maximum)

        def defineEnum(self, path, default, enum_type=None, *valid_names):
            # Java calls it as defineEnum(path, default, EnumClass, "A",
            # "B", ...).  Python has no trailing varargs after a positional
            # slot, so a string in the enum_type slot is really the first
            # valid name: defineEnum(path, default, "A", "B", ...).
            if isinstance(enum_type, str):
                valid_names = (enum_type, *valid_names)
                enum_type = None
            names = tuple(str(name) for name in valid_names)
            if not names and enum_type is not None:
                names = tuple(member.name for member in enum_type)
            if not names:
                raise ValueError(
                    "defineEnum needs valid names or an enum type")
            value = default.name if hasattr(default, "name") else str(default)
            if value not in names:
                raise ValueError(
                    f"Default {value!r} is not a valid enum value {names}")
            return self._define(path, "choice", value, choices=list(names),
                                enum_type=enum_type)

        def build(self):
            return ModConfigSpec(self.api, self._values)


class ConfigPort:
    """The service object handed to dependent mods.

    ``api.get_service('forgeconfigapiport')()`` returns one of these; pass
    the calling mod's own ModAPI to :meth:`builder` so the spec's options
    are registered under that mod (the engine's sandbox scopes settings to
    the caller and requires no permission grant for them).
    """

    def builder(self, api):
        if not callable(getattr(api, "register_setting", None)):
            raise TypeError(
                "builder(api) needs the calling mod's ModAPI (the api object "
                "its pre_init received)")
        return ModConfigSpec.Builder(api)


def pre_init(api):
    api.provide_service(lambda: ConfigPort())