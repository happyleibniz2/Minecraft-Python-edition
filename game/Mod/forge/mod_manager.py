"""High-level mod catalog, lifecycle manager, and safety runtime."""

import json
import logging
import os
import time
from dataclasses import dataclass, replace

from game.Mod.forge.mod_loader import ModLoader
from game.Mod.forge.mod_metadata import (
    ModInfo, discover_mods, normalize_mod_id, source_key,
)
from game.Mod.forge.mod_security import (
    ALL_PERMISSIONS, ModAPI, ModPermissionError, ModRateLimitExceeded,
    PerformanceTracker, SAFE_PERMISSIONS, SENSITIVE_PERMISSIONS,
    SandboxValidator, TokenBucket,
)


class ModLoadError(RuntimeError):
    pass


@dataclass(frozen=True)
class ModOperation:
    ok: bool
    message: str
    affected: tuple = ()


@dataclass(frozen=True)
class ModRecord:
    info: ModInfo
    enabled: bool
    status: str
    error: str
    performance: dict


@dataclass(frozen=True)
class DependencyNode:
    mod_id: str
    depth: int
    status: str
    exists: bool = True
    cycle: bool = False


class ModManager:
    """Own a :class:`ModLoader` without executing mods during discovery.

    Configuration and permission grants are persisted separately from mod
    packages.  Lazy mods can be loaded after startup and explicitly marked
    ``auto_unload`` mods are unloaded after an idle period.
    """

    FRAME_EVENTS = frozenset(('client_tick','player_movement','render_world','render_player','render_container','render_hud','camera_zoom','terrain_pass','distant_terrain'))

    def __init__(self, gl=None, sound=None, settings=None, player=None, gui=None,
                 gc=None, mods_path="mods", config_path=None, data_path=None,
                 clock=time.perf_counter, event_rate=240.0, idle_timeout=30.0,
                 loader_class=ModLoader, progress_callback=None):
        self.mods_path = os.path.abspath(os.fspath(mods_path))
        self.config_path = os.path.abspath(os.fspath(
            config_path or os.path.join(self.mods_path, "mod_manager.json")
        ))
        self.data_path = os.path.abspath(os.fspath(
            data_path or os.path.join(self.mods_path, "data")
        ))
        self.clock = clock
        self.progress_callback = progress_callback
        self.idle_timeout = max(0.1, float(idle_timeout))
        self.event_rate = float(event_rate)
        self._frame_number = 0
        self._frame_calls = {}
        self.infos = {}
        self.records = []
        self.duplicate_ids = set()
        self._sources = {}
        self._source_infos = {}
        self._config = self._read_config()
        self.enabled = {}
        self.quarantined = set()
        self.event_errors = {}
        self._last_activity = {}
        self._pending_reloads = set()
        self._startup_ids = set()
        self._startup_complete = False
        self._apis = {}
        # Per-mod config options declared by loaded mods (code-defined specs;
        # only the chosen values persist in the config file) and the set of
        # mods disabled this session whose change needs a game restart.
        self._setting_specs = {}
        self.restart_required = set()
        self.performance = PerformanceTracker(clock=clock)
        self.rate_limiters = {}
        self.validator = SandboxValidator(self._permission_granted)
        self.loader = loader_class(
            gl=gl, sound=sound, settings=settings, player=player, gui=gui, gc=gc,
            mods_path=self.mods_path, runtime=self,
            source_filter=self._source_enabled_at_startup,
        )
        self.refresh()

    # ------------------------------------------------------------------
    # Metadata and persisted state
    # ------------------------------------------------------------------
    def _read_config(self):
        default = {"version": 1, "enabled": {}, "permissions": {}, "settings": {}}
        try:
            with open(self.config_path, "r", encoding="utf-8") as handle:
                value = json.load(handle)
            if not isinstance(value, dict):
                return default
            enabled = value.get("enabled", {})
            permissions = value.get("permissions", {})
            settings = value.get("settings", {})
            if (not isinstance(enabled, dict) or not isinstance(permissions, dict)
                    or not isinstance(settings, dict)):
                return default
            return {
                "version": 1,
                "enabled": {
                    str(key): bool(state) for key, state in enabled.items()
                    if isinstance(state, bool)
                },
                "permissions": {
                    str(key): [str(item) for item in states]
                    for key, states in permissions.items()
                    if isinstance(states, list)
                },
                "settings": {
                    str(key): {str(name): item for name, item in values.items()}
                    for key, values in settings.items()
                    if isinstance(values, dict)
                },
            }
        except (OSError, ValueError, TypeError):
            return default

    def _save_config(self):
        directory = os.path.dirname(self.config_path)
        os.makedirs(directory, exist_ok=True)
        temporary = self.config_path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self._config, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, self.config_path)

    def refresh(self):
        """Rescan metadata only; imported modules and loaded state are retained."""
        discovered = discover_mods(self.mods_path)
        grouped = {}
        for info in discovered:
            grouped.setdefault(info.mod_id, []).append(info)
        self.duplicate_ids = {
            mod_id for mod_id, infos in grouped.items() if len(infos) > 1
        }
        self.infos = {}
        self._sources = {}
        self._source_infos = {}
        for mod_id, candidates in grouped.items():
            info = candidates[0]
            if len(candidates) > 1:
                info = replace(
                    info,
                    error=(info.error + "; " if info.error else "")
                          + f"Duplicate mod id ({len(candidates)} installations)",
                )
            self.infos[mod_id] = info
            for candidate in candidates:
                key = source_key(candidate.source)
                self._source_infos[key] = info
                if candidate.source == info.source:
                    self._sources[mod_id] = candidate.source
            self.enabled.setdefault(
                mod_id,
                bool(self._config["enabled"].get(mod_id, info.enabled_by_default)),
            )
        loaded_ids = set(self.loader.loaded_mods) if hasattr(self, "loader") else set()
        for mod_id in list(self.enabled):
            if mod_id not in self.infos and mod_id not in loaded_ids:
                self.enabled.pop(mod_id, None)
        self.records = [self.get_record(mod_id) for mod_id in sorted(self.infos)]
        return self.records

    def list_mods(self):
        self.records = [self.get_record(mod_id) for mod_id in sorted(self.infos)]
        return list(self.records)

    def get_info(self, mod_id):
        mod_id = normalize_mod_id(mod_id)
        try:
            return self.infos[mod_id]
        except KeyError as error:
            raise KeyError(f"Unknown mod id: {mod_id}") from error

    def get_record(self, mod_id):
        info = self.get_info(mod_id)
        return ModRecord(
            info=info,
            enabled=self.enabled.get(mod_id, False),
            status=self.status(mod_id),
            error=self.error_for(mod_id),
            performance=self.performance.snapshot(mod_id),
        )

    def error_for(self, mod_id):
        info = self.infos.get(mod_id)
        if info is not None and info.error:
            return info.error
        failure = self.loader.failed_mods.get(mod_id)
        source = self._sources.get(mod_id)
        if failure is None and source is not None:
            failure = self.loader.failed_mods.get(source)
        if failure is not None:
            return str(failure)
        if mod_id in self.quarantined:
            return "Event callbacks were isolated after repeated failures"
        return ""

    # ------------------------------------------------------------------
    # Permissions and contained data
    # ------------------------------------------------------------------
    def requested_permissions(self, mod_id):
        return self.get_info(mod_id).permissions

    def granted_permissions(self, mod_id):
        info = self.get_info(mod_id)
        granted = set(SAFE_PERMISSIONS)
        stored = set(self._config["permissions"].get(mod_id, ()))
        granted.update(
            permission for permission in info.permissions
            if permission in SENSITIVE_PERMISSIONS and permission in stored
        )
        return tuple(sorted(granted & ALL_PERMISSIONS))

    def _permission_granted(self, mod_id, permission):
        if permission in SAFE_PERMISSIONS:
            return True
        return (permission in self.get_info(mod_id).permissions
                and permission in self._config["permissions"].get(mod_id, ()))

    def require_permission(self, mod_id, permission):
        permission = str(permission).strip().lower()
        if permission not in ALL_PERMISSIONS:
            raise ModPermissionError(f"Unknown mod permission: {permission}")
        if not self._permission_granted(mod_id, permission):
            if permission not in self.get_info(mod_id).permissions:
                raise ModPermissionError(
                    f"Mod {mod_id!r} did not declare permission {permission!r}"
                )
            raise ModPermissionError(
                f"Mod {mod_id!r} requires user approval for {permission!r}"
            )
        return True

    def set_permission(self, mod_id, permission, granted):
        permission = str(permission).strip().lower()
        info = self.get_info(mod_id)
        if permission not in SENSITIVE_PERMISSIONS:
            raise ValueError("Only sensitive permissions require explicit grants")
        if permission not in info.permissions:
            raise ValueError(f"Mod {mod_id!r} did not declare {permission!r}")
        permissions = set(self._config["permissions"].get(mod_id, ()))
        if granted:
            permissions.add(permission)
        else:
            permissions.discard(permission)
        self._config["permissions"][mod_id] = sorted(permissions)
        self._save_config()
        return ModOperation(True, f"{permission} {'granted' if granted else 'revoked'}")

    def read_asset(self, mod_id, relative_path, encoding="utf-8"):
        self.require_permission(mod_id, "filesystem.read")
        path = self.loader.get_asset_path(mod_id, relative_path)
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        with open(path, "r", encoding=encoding) as handle:
            return handle.read()

    def write_data(self, mod_id, relative_path, text, encoding="utf-8"):
        self.require_permission(mod_id, "filesystem.write")
        relative_path = os.fspath(relative_path)
        if os.path.isabs(relative_path):
            raise ValueError("Mod data path must be relative")
        root = os.path.realpath(os.path.join(self.data_path, mod_id))
        target = os.path.realpath(os.path.join(root, relative_path))
        if os.path.commonpath((root, target)) != root:
            raise ValueError("Mod data path escapes its isolated data directory")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding=encoding) as handle:
            handle.write(str(text))
        return target

    # ------------------------------------------------------------------
    # Dependency and conflict reporting
    # ------------------------------------------------------------------
    def can_load(self, mod_id, _stack=()):
        mod_id = normalize_mod_id(mod_id)
        info = self.infos.get(mod_id)
        if info is None:
            return False, "Mod is not installed"
        if info.error:
            return False, info.error
        if not self.enabled.get(mod_id, False):
            return False, "Mod is disabled"
        if mod_id in _stack:
            return False, "Circular dependency: " + " -> ".join(_stack + (mod_id,))
        for dependency in info.dependencies:
            dependency_info = self.infos.get(dependency)
            if dependency_info is None:
                return False, f"Missing dependency: {dependency}"
            if not self.enabled.get(dependency, False):
                return False, f"Dependency is disabled: {dependency}"
            valid, reason = self.can_load(dependency, _stack + (mod_id,))
            if not valid:
                return False, reason
        for conflict in info.conflicts:
            if conflict in self.infos and self.enabled.get(conflict, False):
                return False, f"Conflicts with enabled mod: {conflict}"
        return True, ""

    def conflict_warnings(self, mod_id):
        info = self.get_info(mod_id)
        warnings = []
        if mod_id in self.duplicate_ids:
            warnings.append("Another installed package uses this mod id")
        for conflict in info.conflicts:
            if conflict not in self.infos:
                warnings.append(f"Declared conflict {conflict} is not installed")
            elif self.enabled.get(conflict, False):
                warnings.append(f"Conflicts with enabled mod {conflict}")
        for other_id, other in self.infos.items():
            if other_id != mod_id and mod_id in other.conflicts and self.enabled.get(other_id, False):
                warnings.append(f"Enabled mod {other_id} declares a conflict with this mod")
        return sorted(set(warnings))

    def dependency_tree(self, mod_id):
        self.get_info(mod_id)
        result = []
        visiting = set()

        def visit(current, depth):
            info = self.infos.get(current)
            if info is None:
                result.append(DependencyNode(current, depth, "missing", exists=False))
                return
            cycle = current in visiting
            result.append(DependencyNode(current, depth, self.status(current), cycle=cycle))
            if cycle:
                return
            visiting.add(current)
            for dependency in info.dependencies:
                visit(dependency, depth + 1)
            visiting.discard(current)

        visit(mod_id, 0)
        return result

    def status(self, mod_id):
        info = self.infos.get(mod_id)
        if info is None:
            return "missing"
        if info.error:
            return "invalid"
        if not self.enabled.get(mod_id, False):
            return "disabled"
        if mod_id in self.quarantined:
            return "quarantined"
        if mod_id in self.loader.failed_mods or self._source_failure(mod_id):
            return "failed"
        if mod_id in self.loader.loaded_mods:
            return "loaded"
        valid, _reason = self.can_load(mod_id)
        if not valid:
            return "blocked"
        if info.lazy:
            return "lazy"
        return "enabled"

    def _source_failure(self, mod_id):
        source = self._sources.get(mod_id)
        return source in self.loader.failed_mods if source is not None else False

    # ------------------------------------------------------------------
    # Loader runtime callbacks
    # ------------------------------------------------------------------
    def api_for(self, mod_id, base_api):
        api = self._apis.get(mod_id)
        if api is None or api.base_api is not base_api:
            api = ModAPI(self, mod_id, base_api)
            self._apis[mod_id] = api
        return api

    def validate_mod_source(self, info_source, entry_path):
        info = self._source_infos.get(source_key(info_source))
        if info is not None:
            self.validator.validate_mod(info, entry_path)

    def _rate_limiter(self, mod_id):
        limiter = self.rate_limiters.get(mod_id)
        if limiter is None:
            limiter = TokenBucket(self.event_rate, self.event_rate, self.clock)
            self.rate_limiters[mod_id] = limiter
        return limiter

    def invoke_hook(self, mod_id, phase, hook, base_api):
        self._last_activity[mod_id] = self.clock()
        with self.performance.measure(mod_id):
            return hook(self.api_for(mod_id, base_api))

    def invoke_event(self, mod_id, event, callback, payload):
        self._last_activity[mod_id] = self.clock()
        persistence=event in ('world_save','world_load') and self.loader._dispatch_depth==1
        if mod_id in self.quarantined:
            return None
        # A mod following a train can legitimately receive movement, tick,
        # world and HUD once each frame. High FPS must not quarantine it.
        # Repeated/nested dispatch and ordinary events still use the bucket.
        key = (mod_id,event)
        frame_call = (self._frame_number and event in self.FRAME_EVENTS and
                      self.loader._dispatch_depth == 1 and self._frame_calls.get(key) != self._frame_number)
        if frame_call:
            self._frame_calls[key] = self._frame_number
        elif not persistence and not self._rate_limiter(mod_id).allow():
            self.performance.denied(mod_id)
            error = ModRateLimitExceeded(
                f"Mod {mod_id!r} exceeded {self.event_rate:g} events/second"
            )
            self._record_event_error(mod_id)
            raise error
        try:
            with self.performance.measure(mod_id):
                return callback(**payload)
        except Exception:
            # A failed checkpoint is reported to the save/load UI. Keep the
            # listener available for retries; never publish partial mod state.
            if not persistence: self._record_event_error(mod_id)
            raise

    def _record_event_error(self, mod_id):
        count = self.event_errors.get(mod_id, 0) + 1
        self.event_errors[mod_id] = count
        if count >= 3 and mod_id not in self.quarantined:
            self.quarantined.add(mod_id)
            self.loader.events.remove_owner(mod_id)
            logging.error("Quarantined mod %s after %d event failures", mod_id, count)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def on_mod_progress(self, phase, mod_id, index, total):
        """Forward per-mod lifecycle progress to the launcher's loading UI."""
        if self.progress_callback is not None:
            self.progress_callback(phase, mod_id, index, total)

    def _source_enabled_at_startup(self, path):
        return source_key(path) in {
            source_key(self._sources[mod_id]) for mod_id in self._startup_ids
            if mod_id in self._sources
        }

    def _compute_startup_ids(self):
        startup = set()

        def include(mod_id):
            if mod_id in startup:
                return True
            valid, _reason = self.can_load(mod_id)
            if not valid:
                return False
            for dependency in self.infos[mod_id].dependencies:
                if not include(dependency):
                    return False
            startup.add(mod_id)
            return True

        for mod_id, info in self.infos.items():
            if self.enabled.get(mod_id, False) and not info.lazy:
                include(mod_id)
        self._startup_ids = startup

    def load_pre_init(self):
        self.refresh()
        self._compute_startup_ids()
        return self.loader.load_pre_init()

    def load_remaining(self):
        result = self.loader.load_remaining()
        self._startup_complete = True
        return result

    def load_all(self):
        self.load_pre_init()
        return self.load_remaining()

    def load_mod(self, mod_id, retry=False):
        mod_id = normalize_mod_id(mod_id)
        if mod_id in self.loader.loaded_mods:
            self._last_activity[mod_id] = self.clock()
            self._pending_reloads.discard(mod_id)
            return self.loader.loaded_mods[mod_id]
        valid, reason = self.can_load(mod_id)
        if not valid:
            raise ModLoadError(reason)
        for dependency in self.infos[mod_id].dependencies:
            if dependency not in self.loader.loaded_mods:
                self.load_mod(dependency, retry=retry)
        if not self._startup_complete:
            self._startup_ids.add(mod_id)
            return None
        if retry:
            self.loader.failed_mods.pop(mod_id, None)
            source = self._sources.get(mod_id)
            if source is not None:
                self.loader.failed_mods.pop(source, None)
        self.quarantined.discard(mod_id)
        self.event_errors.pop(mod_id, None)
        module = self.loader.load_dynamic(self._sources[mod_id])
        if module is None:
            raise ModLoadError(self.error_for(mod_id) or f"Failed loading {mod_id}")
        self._last_activity[mod_id] = self.clock()
        self._pending_reloads.discard(mod_id)
        return module

    def unload_mod(self, mod_id):
        mod_id = normalize_mod_id(mod_id)
        before = set(self.loader.loaded_mods)
        cleaned = self.loader.unload_mod(mod_id)
        after = set(self.loader.loaded_mods)
        affected = tuple(sorted(before - after))
        for current in affected:
            self._last_activity.pop(current, None)
            self.quarantined.discard(current)
            self.event_errors.pop(current, None)
            self._apis.pop(current, None)
        message = "Unloaded " + ", ".join(affected) if affected else "Mod was not loaded"
        if not cleaned:
            message += "; extracted-file cleanup will be retried"
        return ModOperation(bool(affected), message, affected)

    # ------------------------------------------------------------------
    # Per-mod configuration options (config menus)
    # ------------------------------------------------------------------
    def register_setting(self, mod_id, key, label, kind, default,
                         choices=None, minimum=None, maximum=None):
        """Declare one config option for ``mod_id``; called from a mod hook.

        ``kind`` is ``bool``/``int``/``float``/``str``/``choice``.  Only the
        chosen values persist (in ``mod_manager.json``); the specs live in code
        so a mod's schema and its saved values stay in sync across restarts.
        """
        mod_id = normalize_mod_id(mod_id)
        key = str(key)
        spec = {"label": str(label), "kind": str(kind), "default": default}
        if choices is not None:
            spec["choices"] = [str(choice) for choice in choices]
            if kind != "choice":
                spec["kind"] = "choice"
        if minimum is not None:
            spec["minimum"] = minimum
        if maximum is not None:
            spec["maximum"] = maximum
        self._setting_specs.setdefault(mod_id, {})[key] = spec
        values = self._config["settings"].setdefault(mod_id, {})
        if key not in values:
            values[key] = default
            self._save_config()
        return dict(spec)

    def _coerce_setting(self, spec, value):
        if spec is None:
            return value
        kind = spec.get("kind", "str")
        try:
            if kind == "bool":
                return bool(value)
            if kind == "int":
                value = int(value)
            elif kind == "float":
                value = float(value)
            else:
                value = str(value)
            if "minimum" in spec:
                value = max(spec["minimum"], value)
            if "maximum" in spec:
                value = min(spec["maximum"], value)
            if "choices" in spec and value not in spec["choices"]:
                value = spec["default"]
        except (TypeError, ValueError):
            return spec.get("default")
        return value

    def settings_for(self, mod_id):
        """Return ``[{key,label,kind,value,default,...}]`` for the config menu."""
        mod_id = normalize_mod_id(mod_id)
        specs = self._setting_specs.get(mod_id, {})
        values = self._config["settings"].get(mod_id, {})
        result = []
        for key, spec in specs.items():
            entry = dict(spec)
            entry["key"] = key
            entry["value"] = self._coerce_setting(
                spec, values.get(key, spec["default"]))
            result.append(entry)
        return result

    def get_setting(self, mod_id, key, default=None):
        mod_id = normalize_mod_id(mod_id)
        spec = self._setting_specs.get(mod_id, {}).get(key)
        values = self._config["settings"].get(mod_id, {})
        if key in values:
            return self._coerce_setting(spec, values[key])
        if spec is not None:
            return spec["default"]
        return default

    def set_setting(self, mod_id, key, value):
        """Persist a config value and notify the owning mod of the change."""
        mod_id = normalize_mod_id(mod_id)
        spec = self._setting_specs.get(mod_id, {}).get(key)
        value = self._coerce_setting(spec, value)
        self._config["settings"].setdefault(mod_id, {})[key] = value
        self._save_config()
        try:
            self.loader.events.post("mod_setting_changed", mod_id=mod_id,
                                    key=str(key), value=value)
        except Exception:
            logging.exception("mod_setting_changed dispatch failed")
        return value

    # ------------------------------------------------------------------
    # Restart-required tracking (a disabled mod needs a game restart)
    # ------------------------------------------------------------------
    def restart_pending(self):
        """True when a mod was disabled this session and needs a restart."""
        return bool(self.restart_required)

    def restart_mods(self):
        """Sorted mod ids disabled this session whose change needs a restart."""
        return tuple(sorted(self.restart_required))

    def clear_restart_required(self):
        """Forget pending restarts (called once the game actually restarts)."""
        self.restart_required.clear()

    def set_enabled(self, mod_id, enabled, apply=True):
        mod_id = normalize_mod_id(mod_id)
        self.get_info(mod_id)
        enabled = bool(enabled)
        previous = self.enabled.get(mod_id, False)
        self.enabled[mod_id] = enabled
        self._config["enabled"][mod_id] = enabled
        if not enabled and previous:
            # Disabling a mod needs a game restart to fully take effect (its
            # registered content/textures cannot all be torn down safely at
            # runtime).  Record it so the UI can prompt the gamer to restart.
            self.restart_required.add(mod_id)
        if enabled:
            valid, reason = self.can_load(mod_id)
            if not valid:
                self.enabled[mod_id] = previous
                self._config["enabled"][mod_id] = previous
                self._save_config()
                return ModOperation(False, reason)
        self._save_config()
        if not enabled:
            self._pending_reloads.discard(mod_id)
            operation = self.unload_mod(mod_id) if mod_id in self.loader.loaded_mods else None
            message = "Mod disabled"
            affected = ()
            if operation is not None:
                affected = operation.affected
                self._pending_reloads.update(
                    current for current in affected
                    if current != mod_id and self.enabled.get(current, False)
                )
                if operation.affected:
                    message += "; unloaded " + ", ".join(operation.affected)
            return ModOperation(True, message, affected)
        if apply and self._startup_complete:
            try:
                self.load_mod(mod_id, retry=True)
                # Re-enabling a dependency restores enabled non-lazy dependents
                # that its disable operation took down with it.
                for current in sorted(self._pending_reloads):
                    info = self.infos.get(current)
                    if info is None or info.lazy or not self.enabled.get(current, False):
                        self._pending_reloads.discard(current)
                        continue
                    valid, _reason = self.can_load(current)
                    if valid:
                        self.load_mod(current, retry=True)
            except Exception as error:
                logging.exception("Failed enabling mod %s", mod_id)
                return ModOperation(False, str(error))
        return ModOperation(True, "Mod enabled" + (" (lazy)" if self.infos[mod_id].lazy else ""))

    def request(self, mod_id):
        """Explicitly activate a lazy mod, loading enabled dependencies first."""
        try:
            self.load_mod(mod_id, retry=True)
            return ModOperation(True, f"Loaded {mod_id}")
        except Exception as error:
            return ModOperation(False, str(error))

    def update(self, dt=None):
        """Unload opted-in lazy mods after inactivity; never sleeps or blocks."""
        self._frame_number += 1
        now = self.clock()
        # ``dt`` is accepted for the game's frame-loop convention; monotonic
        # activity timestamps avoid accumulating floating-point frame error.
        timeout = self.idle_timeout
        for mod_id in list(self.loader.loaded_mods):
            info = self.infos.get(mod_id)
            if info is None or not info.lazy or not info.auto_unload:
                continue
            # Never idle-unload a capability that another loaded mod still
            # depends on, even when the dependent has recent activity.
            if any(mod_id in other.dependencies for other in self.infos.values()
                   if other.mod_id in self.loader.loaded_mods):
                continue
            last = self._last_activity.get(mod_id, now)
            if now - last >= timeout:
                self.unload_mod(mod_id)

    def post(self, event, **payload):
        return self.loader.post(event, **payload)

    def close(self):
        self.loader.close()
        self._startup_complete = False


__all__ = [
    "DependencyNode", "ModLoadError", "ModManager", "ModOperation", "ModRecord",
]
