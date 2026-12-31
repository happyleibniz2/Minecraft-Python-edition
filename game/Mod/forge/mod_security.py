"""Capability checks, sandbox guardrails, rate limits, and mod profiling.

The controls in this module contain mistakes and misbehaving event handlers.  As
with every in-process Python plugin system, they are not a security boundary for
deliberately malicious native code; only install trusted mods.
"""

import ast
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass


SAFE_PERMISSIONS = frozenset({"registry", "events", "assets"})
SENSITIVE_PERMISSIONS = frozenset({
    "filesystem.read", "filesystem.write", "network", "subprocess",
    "system", "scene", "rendering",
})
ALL_PERMISSIONS = SAFE_PERMISSIONS | SENSITIVE_PERMISSIONS

_IMPORT_PERMISSIONS = {
    "ctypes": "system",
    "importlib": "system",
    "os": "system",
    "sys": "system",
    "socket": "network",
    "urllib": "network",
    "http": "network",
    "ftplib": "network",
    "subprocess": "subprocess",
    "multiprocessing": "subprocess",
    "pathlib": "filesystem.read",
    "shutil": "filesystem.write",
    "pyglet": "rendering",
}
_BLOCKED_CALLS = frozenset({
    "open", "eval", "exec", "compile", "__import__", "input", "breakpoint",
    "exit", "quit",
})
_SAFE_IMPORTS = frozenset({
    "__future__", "math", "random", "json", "time", "dataclasses", "enum",
    "collections", "functools", "itertools", "heapq", "typing", "string",
    "re", "hashlib", "colorsys",
})


class ModPermissionError(PermissionError):
    """A mod requested a capability that was not declared and granted."""


class ModRateLimitExceeded(RuntimeError):
    """A mod exceeded its non-blocking event callback budget."""


class ModSandboxError(ValueError):
    """Sandboxed source uses a capability that is not available to it."""


class TokenBucket:
    """Small non-blocking token bucket; callers are rejected, never slept."""

    def __init__(self, rate=240.0, burst=240.0, clock=time.perf_counter):
        self.rate = max(1.0, float(rate))
        self.burst = max(1.0, float(burst))
        self.clock = clock
        self.tokens = self.burst
        self.updated = self.clock()
        self.denied = 0

    def allow(self, cost=1.0):
        now = self.clock()
        elapsed = max(0.0, now - self.updated)
        self.updated = now
        self.tokens = min(self.burst, self.tokens + elapsed * self.rate)
        cost = max(0.0, float(cost))
        if self.tokens < cost:
            self.denied += 1
            return False
        self.tokens -= cost
        return True


@dataclass
class ModMetrics:
    calls: int = 0
    total_seconds: float = 0.0
    last_seconds: float = 0.0
    maximum_seconds: float = 0.0
    average_seconds: float = 0.0
    slow_calls: int = 0
    denied_calls: int = 0


class PerformanceTracker:
    """Track CPU time attributed to mod hooks and event callbacks."""

    def __init__(self, clock=time.perf_counter, slow_threshold=0.008):
        self.clock = clock
        self.slow_threshold = float(slow_threshold)
        self.metrics = {}

    @contextmanager
    def measure(self, mod_id):
        started = self.clock()
        try:
            yield
        finally:
            self.record(mod_id, max(0.0, self.clock() - started))

    def record(self, mod_id, duration):
        metric = self.metrics.setdefault(mod_id, ModMetrics())
        metric.calls += 1
        metric.total_seconds += duration
        metric.last_seconds = duration
        metric.maximum_seconds = max(metric.maximum_seconds, duration)
        # An exponential moving average remains useful with a fixed small
        # sample count and does not retain per-frame arrays.
        weight = 1.0 if metric.calls == 1 else 0.05
        metric.average_seconds += weight * (duration - metric.average_seconds)
        if duration >= self.slow_threshold:
            metric.slow_calls += 1

    def denied(self, mod_id):
        metric = self.metrics.setdefault(mod_id, ModMetrics())
        metric.denied_calls += 1

    def snapshot(self, mod_id):
        metric = self.metrics.get(mod_id, ModMetrics())
        return {
            "calls": metric.calls,
            "total_ms": metric.total_seconds * 1000.0,
            "last_ms": metric.last_seconds * 1000.0,
            "maximum_ms": metric.maximum_seconds * 1000.0,
            "average_ms": metric.average_seconds * 1000.0,
            "slow_calls": metric.slow_calls,
            "denied_calls": metric.denied_calls,
        }


class SandboxValidator:
    """Static guardrails for mods that opt into ``"sandbox": true``.

    The validator intentionally rejects obvious process/network/escape hatches.
    API asset helpers remain available with their explicit permissions.
    """

    def __init__(self, permission_check):
        self.permission_check = permission_check

    def validate_mod(self, info, entry_path):
        if not info.sandbox:
            return
        paths = self._python_files(info, entry_path)
        if len(paths) > 256:
            raise ModSandboxError("Sandboxed mod contains too many Python files")
        for path in paths:
            self.validate_file(info, path)

    @staticmethod
    def _python_files(info, entry_path):
        entry_path = os.path.realpath(entry_path)
        source_path = os.path.realpath(info.source)
        root = os.path.dirname(entry_path)
        package = (os.path.basename(source_path) == "mod.py"
                   or source_path.lower().endswith(".mcpymod"))
        if not package:
            return [entry_path]
        paths = []
        for current, directories, files in os.walk(root):
            directories[:] = [name for name in directories if name != "__pycache__"]
            for filename in files:
                if filename.endswith(".py"):
                    paths.append(os.path.join(current, filename))
        return sorted(paths)

    def validate_file(self, info, path):
        if os.path.getsize(path) > 1024 * 1024:
            raise ModSandboxError(f"Sandboxed Python file is too large: {path}")
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
        try:
            tree = ast.parse(source, filename=path)
        except SyntaxError as error:
            raise ModSandboxError(f"Invalid Python in {path}: {error}") from error
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = ([alias.name for alias in node.names]
                         if isinstance(node, ast.Import) else [node.module or ""])
                for name in names:
                    self._check_import(info, name, path, node.lineno)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in _BLOCKED_CALLS:
                    raise ModSandboxError(
                        f"{path}:{node.lineno}: {node.func.id}() is unavailable in "
                        "the mod sandbox; use the scoped ModAPI helpers"
                    )
            elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
                raise ModSandboxError(
                    f"{path}:{node.lineno}: dunder attribute access is unavailable "
                    "in the mod sandbox"
                )

    def _check_import(self, info, name, path, line):
        root = name.split(".", 1)[0]
        if root in _SAFE_IMPORTS or not root:
            return
        permission = _IMPORT_PERMISSIONS.get(root)
        if permission is None:
            # Game/SDK imports are ordinary in-process plugins. The permission
            # system still guards the capabilities exposed through ModAPI.
            return
        if not self.permission_check(info.mod_id, permission):
            raise ModSandboxError(
                f"{path}:{line}: import {name!r} requires declared and granted "
                f"permission {permission!r}"
            )


class ModAPI:
    """A mod-specific capability proxy around the legacy ``ForgeAPI``."""

    _METHOD_PERMISSIONS = {
        "subscribe": "events",
        "get_asset_path": "assets",
        "register_entity": "registry",
        "register_item": "registry",
        "register_block": "registry",
        "register_light_source": "registry",
        "register_spawn_egg": "registry",
        "register_face_tiles": "registry",
        "register_world_component": "registry",
        "provide_service": "registry",
        "get_service": "registry",
        "on_unload": "events",
        # Declarative content/element API (game.Mod.forge.content_api).
        "register_element": "registry",
        "register_command": "registry",
        "get_elements": "registry",
        "find_element": "registry",
        "elements_by_owner": "registry",
        "element_kinds": "registry",
        "register_placeholder": "registry",
        "resolve_placeholders": "registry",
        "list_placeholders": "registry",
        "set_placeholder_options": "registry",
        "register_container_block": "registry",
    }
    _ATTRIBUTE_PERMISSIONS = {
        "scene": "scene",
        "player": "scene",
        "gui": "scene",
        "settings": "scene",
        "sound": "scene",
        "loader": "system",
        "events": "events",
    }

    def __init__(self, manager, mod_id, base_api):
        self.manager = manager
        self.mod_id = mod_id
        self.base_api = base_api

    def require(self, permission):
        return self.manager.require_permission(self.mod_id, permission)

    def read_asset(self, relative_path, encoding="utf-8"):
        return self.manager.read_asset(self.mod_id, relative_path, encoding)

    def write_data(self, relative_path, text, encoding="utf-8"):
        return self.manager.write_data(self.mod_id, relative_path, text, encoding)

    # Per-mod configuration options.  These are scoped to the calling mod's own
    # id, so no permission grant is required; the values persist across restarts
    # and surface in the mod menu's configuration section.
    def register_setting(self, key, label, kind, default, choices=None,
                         minimum=None, maximum=None):
        return self.manager.register_setting(
            self.mod_id, key, label, kind, default,
            choices=choices, minimum=minimum, maximum=maximum,
        )

    def get_setting(self, key, default=None):
        return self.manager.get_setting(self.mod_id, key, default)

    def set_setting(self, key, value):
        return self.manager.set_setting(self.mod_id, key, value)

    def __getattr__(self, name):
        permission = (self._METHOD_PERMISSIONS.get(name)
                      or self._ATTRIBUTE_PERMISSIONS.get(name))
        if permission is None:
            raise AttributeError(f"ModAPI does not expose {name!r}")
        self.require(permission)
        return getattr(self.base_api, name)


__all__ = [
    "ALL_PERMISSIONS", "ModAPI", "ModMetrics", "ModPermissionError",
    "ModRateLimitExceeded", "ModSandboxError", "PerformanceTracker",
    "SAFE_PERMISSIONS", "SENSITIVE_PERMISSIONS", "SandboxValidator", "TokenBucket",
]
