"""Envelope local-mail adaptation; pure runtime exports have no pyglet dependency."""

from .runtime import (
    Delivery, MailError, MailRuntime, MailService, clone_stack, compose_letter,
    get_runtime, pack_package, travel_duration, unpack_package,
)

__all__ = [
    "Delivery", "MailError", "MailRuntime", "MailService", "clone_stack",
    "compose_letter", "get_runtime", "pack_package", "travel_duration",
    "unpack_package",
]
