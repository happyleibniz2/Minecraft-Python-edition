"""Animation service deployed through the loader's dependency graph."""

from mods.geckolib.animation import Clip


def pre_init(api):
    api.provide_service(Clip.from_document)
