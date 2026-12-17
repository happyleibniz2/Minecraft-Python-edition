"""Snapshot dispatch, in registration order, to listeners for an exact event type."""

from collections import defaultdict
from dataclasses import dataclass


@dataclass
class RegisterWorldgen:
    registry: object


class Events:
    worldgen_event=RegisterWorldgen

    def __init__(self,api): self.listeners=defaultdict(list); self.api=api

    def listen(self,event,callback):
        group=self.listeners[event]; group.append(callback)
        self.api.on_unload(lambda:group.remove(callback))

    def fire(self,event):
        for callback in tuple(self.listeners.get(type(event),())):
            callback(event)
            if getattr(event,'cancelled',False): break


def pre_init(api):
    bus=Events(api); api.provide_service(lambda:bus)
