"""Measured manual GC scheduling around render and loading boundaries."""

import gc
import time
from contextlib import contextmanager


class GCController:
    def __init__(self, collector=gc, clock=time.perf_counter, collection_interval=2.0):
        self.collector = collector
        self.clock = clock
        self.collection_interval = max(0.0, float(collection_interval))
        self.critical_depth = 0
        self.was_enabled = True
        self.last_collection = float("-inf")
        self.collections = 0
        self.collection_seconds = 0.0
        self.maximum_collection_seconds = 0.0
        self.critical_frames = 0

    def _suspend(self):
        if self.critical_depth == 0:
            self.was_enabled = bool(self.collector.isenabled())
            if self.was_enabled:
                self.collector.disable()
        self.critical_depth += 1

    def _resume(self):
        self.critical_depth -= 1
        if self.critical_depth < 0:
            self.critical_depth = 0
            raise RuntimeError("Unbalanced GC critical section")
        if self.critical_depth == 0 and self.was_enabled:
            self.collector.enable()

    @contextmanager
    def render_tick(self):
        """Suspend automatic cyclic GC only for one intensive render section."""
        self._suspend()
        self.critical_frames += 1
        try:
            yield
        finally:
            self._resume()

    def collect_loading(self, generation=0, force=False):
        """Collect at loading/menu boundaries, never inside a render section."""
        if self.critical_depth:
            return False
        now = self.clock()
        if not force and now - self.last_collection < self.collection_interval:
            return False
        started = self.clock()
        # gc.collect works even when automatic collection is disabled. Preserve
        # the caller's enabled/disabled state instead of forcing it on globally.
        self.collector.collect(generation)
        duration = max(0.0, self.clock() - started)
        self.last_collection = self.clock()
        self.collections += 1
        self.collection_seconds += duration
        self.maximum_collection_seconds = max(self.maximum_collection_seconds, duration)
        return True

    @contextmanager
    def loading_screen(self, force_full_collect=True):
        """Run loading work and always perform the requested boundary cleanup."""
        try:
            yield
        finally:
            self.collect_loading(2 if force_full_collect else 0, force=True)

    def stats(self):
        return {
            "collections": self.collections,
            "total_ms": self.collection_seconds * 1000.0,
            "maximum_ms": self.maximum_collection_seconds * 1000.0,
            "critical_frames": self.critical_frames,
            "critical_depth": self.critical_depth,
        }


__all__ = ["GCController"]
