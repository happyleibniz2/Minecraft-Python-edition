"""Minimal safe event API example."""

added = 0
removed = 0


def pre_init(api):
    api.subscribe("block_added", on_block_added)
    api.subscribe("block_removed", on_block_removed)


def on_block_added(scene, position, block):
    global added
    added += 1


def on_block_removed(scene, position, block):
    global removed
    removed += 1
