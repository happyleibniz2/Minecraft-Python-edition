"""Template mod. Copy this directory to mods/my_mod before editing."""


def pre_init(api):
    """Register content and event listeners before world initialization."""
    api.subscribe("client_tick", on_client_tick)


def init(api):
    """Run after GUI/core resources exist. No resources are required here."""


def post_init(api):
    """Run after every eager mod completed its init phase."""


def on_client_tick(scene, dt):
    """Keep callbacks short; the manager profiles and rate-limits this call."""
    del scene, dt
