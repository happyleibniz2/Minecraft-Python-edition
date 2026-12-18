"""Deduplicated, directional, priority block/logic update scheduling."""

import heapq
import itertools
import logging
import time


class BlockUpdateScheduler:
    DIRECTIONS = (
        (-1, 0, 0), (1, 0, 0), (0, -1, 0),
        (0, 1, 0), (0, 0, -1), (0, 0, 1),
    )

    def __init__(self, clock=time.perf_counter):
        self.clock = clock
        self.tick = 0
        self.sequence = itertools.count()
        self.heap = []
        self.pending = {}
        self.signatures = {}
        self.handlers = {}
        self.processed = 0
        self.suppressed = 0

    def register_handler(self, kind, callback):
        self.handlers[str(kind)] = callback
        return callback

    def schedule(self, position, kind="logic", priority=0, delay=0, payload=None):
        position = tuple(position)
        kind = str(kind)
        key = (kind, position)
        entry = (self.tick + max(0, int(delay)), -int(priority), next(self.sequence),
                 key, payload)
        previous = self.pending.get(key)
        if previous is not None and previous[:2] <= entry[:2]:
            self.suppressed += 1
            return False
        self.pending[key] = entry
        heapq.heappush(self.heap, entry)
        return True

    def notify_input_changed(self, position, inputs, kind="logic", priority=0,
                             delay=0, direction=None):
        position = tuple(position)
        kind = str(kind)
        signature = repr((direction, inputs))
        signature_key = (kind, position)
        if self.signatures.get(signature_key) == signature:
            self.suppressed += 1
            return False
        self.signatures[signature_key] = signature
        return self.schedule(
            position, kind, priority, delay,
            {"inputs": inputs, "direction": direction},
        )

    def notify_neighbors(self, position, inputs, kind="logic", priority=0):
        """Notify only six directional neighbors, and only when inputs change."""
        scheduled = 0
        for direction in self.DIRECTIONS:
            neighbor = tuple(position[index] + direction[index] for index in range(3))
            scheduled += self.notify_input_changed(
                neighbor, inputs, kind=kind, priority=priority,
                direction=tuple(-value for value in direction),
            )
        return scheduled

    def process(self, tick=None, max_updates=128, time_budget=0.0):
        if tick is not None:
            self.tick = max(self.tick, int(tick))
        deadline = self.clock() + time_budget if time_budget > 0 else None
        processed = 0
        while self.heap and self.heap[0][0] <= self.tick and processed < max_updates:
            entry = heapq.heappop(self.heap)
            key = entry[3]
            if self.pending.get(key) is not entry:
                continue
            self.pending.pop(key, None)
            handler = self.handlers.get(key[0])
            if handler is not None:
                try:
                    handler(key[1], entry[4])
                except Exception:
                    logging.exception("Block update handler failed for %s at %s", key[0], key[1])
            processed += 1
            self.processed += 1
            if deadline is not None and processed % 16 == 0 and self.clock() >= deadline:
                break
        self.tick += 1
        return processed

    def clear(self):
        self.heap.clear()
        self.pending.clear()
        self.signatures.clear()

    def snapshot(self):
        return [(kind,pos,max(0,due-self.tick),-priority,payload)
                for due,priority,_,(kind,pos),payload in sorted(self.pending.values()) if kind in self.handlers]

    def restore(self,entries):
        self.clear()
        for kind,pos,delay,priority,payload in entries:
            self.schedule(pos,kind,priority,delay,payload)

    def __len__(self):
        return len(self.pending)


__all__ = ["BlockUpdateScheduler"]
