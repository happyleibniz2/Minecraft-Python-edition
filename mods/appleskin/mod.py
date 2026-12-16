"""Food values shared by the preview and consumption. No HUD-only fake gains."""

import math

# (food points, saturation modifier). Raw foods are obtainable Naturalist drops.
FOODS = {name: (2, .3) for name in ('duck', 'venison', 'bushmeat', 'drumstick',
         'mammoth_meat', 'bass', 'catfish', 'piranha', 'clam_meat', 'crab_meat')}
FOODS.update({'apple': (4, .3), 'bread': (5, .6), 'morsel': (1, .2)})


class Nutrition:
    def __init__(self, data=None):
        data = data or {}
        self.food = max(0, min(20, int(data.get('food', 20))))
        self.saturation = max(0., min(self.food, float(data.get('saturation', 5.))))
        self.exhaustion = max(0., min(4., float(data.get('exhaustion', 0.))))
        self.last = None
        self.regen = 0.

    def preview(self, name):
        points, modifier = FOODS.get(name, (0, 0.))
        if self.food == 20:
            return self.food, self.saturation
        new_food = min(20, self.food + points)
        return new_food, min(new_food, self.saturation + 2 * points * modifier)

    def expend(self, amount):
        self.exhaustion += amount
        while self.exhaustion >= 4:
            self.exhaustion -= 4
            if self.saturation > 0:
                self.saturation = max(0., self.saturation - 1.)
            else:
                self.food = max(0, self.food - 1)

    def save(self):
        return {k: getattr(self, k) for k in ('food', 'saturation', 'exhaustion')}


def state(player):
    if not hasattr(player, '_nutrition'):
        player._nutrition = Nutrition()
    return player._nutrition


def use(scene, player, stack, **kwargs):
    if player.is_spectator or player.playerDead or not stack[1] or stack[0] not in FOODS:
        return False
    n = state(player)
    if n.food >= 20:
        return False
    n.food, n.saturation = n.preview(stack[0])
    stack[1] -= 1
    if not stack[1]:
        stack[:] = ['', 0]
    return True


def tick(scene, dt):
    p = scene.player
    n = state(p)
    x, _, z = p.position
    if p.playerDead:
        p._nutrition = Nutrition()
        return
    if not p.is_spectator:
        if n.last is not None:
            distance = math.hypot(x-n.last[0], z-n.last[1])
            if distance <= 10 * dt:  # no walking cost for teleports/drive flight
                n.expend(distance * (.1 if p.is_sprinting else .01))
        n.regen = n.regen + dt if n.food >= 18 and 0 < p.hp < 20 else 0.
        if n.regen >= 4.:
            p.hp = min(20, p.hp + 1)
            n.expend(6.)
            n.regen = 0.
    n.last = (x, z) if not p.is_spectator else None


def hud(scene, dt):
    p = scene.player
    if p.is_spectator or not scene.allowEvents.get('showCrosshair', True):
        return
    n = state(p)
    stack = p.inventory.inventory[p.inventory.activeInventory]
    food, sat = n.preview(stack[0] if stack[1] else '')
    x, y = scene.WIDTH // 2 + 72, 58
    r = scene.gui.renderer
    r.rect(x, y, 108, 11, color=(31,24,20,210), layer=23)
    for level, forecast, color, height in ((n.food, food, (223,131,56,255), 5),
                                           (n.saturation, sat, (246,203,87,255), 2)):
        r.rect(x+3, y+2, forecast*5, height, color=(119,95,71,255), layer=24)
        r.rect(x+3, y+2, level*5, height, color=color, layer=25)
        y += 6
    if stack[0] in FOODS:
        r.text(f'Food {n.food} → {food}   Sat {n.saturation:.1f} → {sat:.1f}',
               x+104, y+2, size=9, anchor_x='right', layer=25)


def pre_init(api):
    api.subscribe('item_used', use)
    api.subscribe('client_tick', tick)
    api.subscribe('render_hud', hud)
    api.subscribe('world_save', lambda scene: state(scene.player).save())
    api.subscribe('world_load', lambda scene, data: setattr(scene.player, '_nutrition', Nutrition(data)))
    api.subscribe('world_reset', lambda scene: setattr(scene.player, '_nutrition', Nutrition()))
