"""Crosshair inspection using the same obstruction rules as melee picking."""

from game.Items import can_harvest, required_tool


def inspect(scene):
    p = scene.player
    target = scene.hitTestEntity(p.position, p.get_sight_vector(), 4.)
    if target is not None:
        name = getattr(target, 'entity_id', type(target).__name__)
        return name.replace('_', ' ').title(), f'Health: {target.hp:g}'
    pos = getattr(scene, 'target_block', None)
    cube = scene.cubes.cubes.get(pos)
    if cube is None:
        return None
    tool = required_tool(cube.name)
    held = p.inventory.inventory[p.inventory.activeInventory]
    details = ' / '.join(map(str, pos))
    if tool:
        details += ' | ' + (tool if can_harvest(held[0], cube.name) else 'Needs ' + tool)
    if scene.destroy.destroyStage >= 0 and scene.destroy.destroyPos == pos:
        details += f' | Mining {min(100, int(scene.destroy.destroyStage * 10))}%'
    return cube.name.replace('_', ' ').title(), details


def pre_init(api):
    remaining = 0.
    cached = None

    def hud(scene, dt):
        nonlocal cached, remaining
        if not scene.allowEvents.get('showCrosshair', True):
            return
        remaining -= dt
        if remaining <= 0:
            cached = inspect(scene)
            remaining = .1
        if cached:
            x, y = scene.WIDTH // 2, scene.HEIGHT - 8
            r = scene.gui.renderer
            w = max(r.measure_text(cached[0], 12), r.measure_text(cached[1], 9)) + 18
            r.rect(x-w/2, y-38, w, 38, color=(20,16,24,215), layer=24)
            r.text(cached[0], x, y-14, size=12, anchor_x='center', layer=25)
            r.text(cached[1], x, y-30, size=9, anchor_x='center', layer=25)

    def reset(scene):
        nonlocal cached, remaining
        cached, remaining = None, 0.

    api.subscribe('render_hud', hud)
    api.subscribe('world_reset', reset)
