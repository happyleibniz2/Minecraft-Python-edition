"""Silent acoustic captions for positional cues from the existing sound stub."""

import math

MATERIALS = {'glass': .80, 'leaves_oak': .9, 'leaves_taiga': .9,
             'sand': .44, 'dirt': .50, 'planks_oak': .65}


def analyze(cubes, listener, source, yaw):
    delta = tuple(b-a for a, b in zip(listener, source))
    distance = math.sqrt(sum(d*d for d in delta))
    if not 0 < distance < 32:
        return None
    # March at quarter-voxel resolution, charge each intervening cell once,
    # excluding the listener and sound-producing block themselves.
    steps = math.ceil(distance*4)
    previous = tuple(round(v) for v in listener)
    end = tuple(round(v) for v in source)
    transmission = 1.
    for i in range(1, steps):
        cell = tuple(math.floor(a+d*i/steps+.5) for a, d in zip(listener, delta))
        if cell == end:
            break
        if cell != previous and cell in cubes.collidable:
            transmission *= MATERIALS.get(cubes.cubes[cell].name, .35)
        previous = cell
    # Six short reflection probes; open air has no early reflections.
    origin = tuple(round(v) for v in listener)
    reflection = 0.
    for axis in range(3):
        for sign in (-1, 1):
            cell = list(origin)
            for length in range(1, 9):
                cell[axis] += sign
                if tuple(cell) in cubes.collidable:
                    reflection += 1 - length/9
                    break
    yaw = math.radians(yaw)
    pan = (delta[0]*math.cos(yaw) + delta[2]*math.sin(yaw))/distance
    return (1-distance/32)**2 * transmission, transmission, reflection/6, pan


def pre_init(api):
    def cue(scene, position):
        result = analyze(scene.cubes, scene.player.position, position, scene.player.rotation[1])
        if result is None:
            return
        gain, transmission, echo, pan = result
        if gain > .005:
            side = '< ' if pan < -.25 else ''
            tail = ' >' if pan > .25 else ''
            label = 'Muffled' if transmission < .8 else 'Clear'
            scene._acoustic_caption = side + label + (' · echo' if echo > .35 else '') + tail, scene.light.elapsed

    def hud(scene, dt):
        caption, at = getattr(scene, '_acoustic_caption', ('', -10))
        if 0 <= scene.light.elapsed-at <= 1.25 and scene.allowEvents.get('showCrosshair', True):
            scene.gui.renderer.text(caption, scene.WIDTH-12, 72, size=10, anchor_x='right', layer=26)

    api.subscribe('sound_cue', cue)
    api.subscribe('render_hud', hud)
    api.subscribe('world_reset', lambda scene: setattr(scene, '_acoustic_caption', ('', -10)))
