"""One writer for the local game. Capture and commit callbacks run on the game thread."""

import logging
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

from game.world.SaveManager import capture_world, read_world, write_world


class Checkpoints:
    def __init__(self, interval=60., clock=monotonic):
        self.interval, self.clock = interval, clock
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='world-checkpoint')
        self.job = None
        self.manual = False
        self.failed = False
        self.next_save = clock()+interval

    def read(self, directory):
        return self.worker.submit(read_world, directory, compact=True)

    def entered(self):
        self.manual = False
        self.next_save = self.clock()+self.interval

    def _submit(self, directory, world, scene, name, manual):
        data = capture_world(world, scene)
        previous = dict(getattr(world, '_saved_mod_state', {}))
        future = self.worker.submit(write_world, directory, data, name, getattr(world,'_used_backup',False))
        self.job = future, world, data['mod_state'], previous, manual

    def _finish(self):
        future, world, state, previous, manual = self.job
        try:
            future.result()
            # A mod may have detached and supplied NEW state while I/O ran.
            current = dict(getattr(world, '_saved_mod_state', {}))
            for key, value in state.items():
                if key not in current or current[key] is previous.get(key): current[key]=value
            world._saved_mod_state = current
            world._used_backup = False
            show_message = manual or self.failed
            self.failed = False
            return 'World saved' if show_message else None
        finally:
            self.job = None

    def tick(self, directory, world, scene, name):
        """Called in active worlds only. Never wait for disk I/O in a frame."""
        try:
            if self.job:
                if not self.job[0].done(): return None
                message=self._finish()
                if message: return message
            if self.manual or self.clock() >= self.next_save:
                # Automatic capture can use the next completed chunk boundary;
                # avoid a forced burst of generation on the autosave frame.
                if not self.manual and world._stream_cursor is not None and self.clock()-self.next_save<2.: return None
                self._submit(directory, world, scene, name, self.manual)
                self.entered()
        except Exception as error:
            logging.exception('World checkpoint failed')
            self.manual=False; self.failed=True; self.next_save=self.clock()+min(15.,self.interval)
            return f'Save failed: {error}. Your world is still open; press F6 to retry.'
        return None

    def flush(self, directory, world, scene, name):
        """Save the latest live state before leaving, even after an earlier failed autosave."""
        if self.job:
            try: self._finish()
            except Exception: logging.exception('Retrying after failed background checkpoint')
        self._submit(directory, world, scene, name, True)
        self._finish()
        self.entered()

    def close(self):
        try:
            if self.job: self._finish()
        finally: self.worker.shutdown(wait=True)
