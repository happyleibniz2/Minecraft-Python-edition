import math

# Must run before pyglet.gl/pyglet.window/pyglet.image are imported: pyglet 2.x
# otherwise creates a hidden 1x1 shadow window and a second GL context, and
# the game must own exactly one window/context.
import pyglet
pyglet.options['shadow_window'] = False
from OpenGL.GL import *
from game.entity.Entity import Entity
import settings

class Zombie(Entity):
    SAVE_KIND = 'zombie'
    _uses_staggered_ai = True
    _ai_speed_scale = 60.0
    MODEL_SCALE = 0.0625
    GROUND_OFFSET = 0.25

    def __init__(self, gl):
        super().__init__(gl)
        self.width = 0.6
        self.height = 1.95

        # Load texture
        try:
            image = pyglet.image.load("textures/mobs/zombie.png")
            self.texture = image.get_texture()
            self.tex_id = self.texture.id
            glBindTexture(GL_TEXTURE_2D, self.tex_id)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
            self.has_texture = True
            self.tex_w = image.width
            self.tex_h = image.height
        except:
            self.has_texture = False
            self.tex_w, self.tex_h = 64, 32
            print("Warning: zombie.png not found – using blank texture")

        # Model parts (RubyDung exact offsets)
        self.parts = [
            (-4, -8, -4, 8, 8, 8,  0,  0,  0,  0,  0),   # head
            (-4,  0, -2, 8, 12, 4,  0,  0,  0, 16, 16),  # body
            (-3, -2, -2, 4, 12, 4, -5,  2,  0, 40, 16),  # left arm
            (-1, -2, -2, 4, 12, 4,  5,  2,  0, 40, 16),  # right arm
            (-2,  0, -2, 4, 12, 4, -2, 12,  0,  0, 16),  # left leg
            (-2,  0, -2, 4, 12, 4,  2, 12,  0,  0, 16),  # right leg
        ]

        self.time = 0
        self.limb_swing = 0.0
        self.limb_amount = 0.0
        self.follow_range = 32
        self.stop_distance = 1
        self.jump_velocity = 5.5
        self.jump_cooldown = 0
        self.attack_cooldown = 0.0

    def update(self, dt):
        if self.is_dead:
            return
        if settings.DIFFICULTY == "PEACEFUL":
            self.die()
            return
        self.tick_combat(dt)
        self.time += dt * 10
        self.jump_cooldown = max(0, self.jump_cooldown - dt)
        self.attack_cooldown = max(0, self.attack_cooldown - dt)
        if getattr(self, "_ai_sleep", False):
            self._chase_active = False
            return

        move_x = 0
        move_z = 0
        player = getattr(self.gl, 'player', None)
        if (player is not None and not getattr(player, 'playerDead', False)
                and not getattr(player, "is_spectator", False)):
            dx = player.position[0] - self.position[0]
            dy = player.position[1] - self.position[1]
            dz = player.position[2] - self.position[2]
            dist = getattr(self, "_vector_player_distance", math.hypot(dx, dz))
            attack_distance = getattr(
                self, "_vector_player_3d_distance", math.sqrt(dx * dx + dy * dy + dz * dz),
            )
            decision = getattr(self, "_ai_decision_ready", True)
            if decision:
                if dist > 0:
                    self.rotation[1] = getattr(
                        self, "_vector_player_yaw", math.degrees(math.atan2(dx, dz)),
                    )
                self._chase_active = self.stop_distance < dist <= self.follow_range
                if dist > 0:
                    self._chase_nx = dx / dist
                    self._chase_nz = dz / dist
            if getattr(self, "_chase_active", False):
                step = min(self.speed * dt * 60, max(0.0, dist - self.stop_distance))
                move_x = self._chase_nx * step
                move_z = self._chase_nz * step
            # Attack eligibility and cooldowns stay responsive even when chase
            # decisions are throttled; only expensive direction decisions sleep.
            if (attack_distance <= 1.43
                    and self.attack_cooldown == 0
                    and self._can_reach_player(player)):
                damage = {"EASY": 2.5, "NORMAL": 3, "HARD": 4.5}[settings.DIFFICULTY]
                self.attack_cooldown = 1.0
                player.hurt(damage, "zombie", self)
        else:
            self._chase_active = False

        if move_x == 0 and move_z == 0 and self.dy <= 0 and self._is_grounded():
            self.dy = 0.0
            self.bInAir = False
            self.limb_amount += (0.0 - self.limb_amount) * min(1.0, dt * 8)
            return

        start_x, start_z = self.position[0], self.position[2]
        sub_steps = 10
        sub_dt = dt / sub_steps
        step_x = move_x / sub_steps
        step_z = move_z / sub_steps
        for _ in range(sub_steps):
            was_grounded = self._is_grounded()
            target_x = self.position[0] + step_x
            target_z = self.position[2] + step_z
            self.move(sub_dt, step_x, 0, step_z)

            blocked = (abs(self.position[0] - target_x) > 1e-5 or
                       abs(self.position[2] - target_z) > 1e-5)
            if blocked and was_grounded and self.jump_cooldown == 0:
                self.dy = self.jump_velocity
                self.jump_cooldown = 0.35

        self.bInAir = not self._is_grounded()
        distance = math.hypot(self.position[0] - start_x, self.position[2] - start_z)
        target_amount = min(1.0, distance / max(self.speed * dt * 60, 1e-6))
        self.limb_amount += (target_amount - self.limb_amount) * min(1.0, dt * 8)
        self.limb_swing += distance * 6.0

    def _can_reach_player(self, player):
        """Reject melee attacks when a solid block separates both entities."""
        hit_test = getattr(getattr(self.gl, "cubes", None), "hitTest", None)
        if hit_test is None:
            return True
        origin = (self.position[0], self.position[1], self.position[2])
        offset = tuple(player.position[index] - origin[index] for index in range(3))
        distance = math.sqrt(sum(value * value for value in offset))
        if distance <= 1e-6:
            return True
        direction = tuple(value / distance for value in offset)
        block, _ = hit_test(origin, direction, dist=max(1, math.ceil(distance)))
        if block is None:
            return True
        block_offset = tuple(block[index] - origin[index] for index in range(3))
        block_distance = sum(block_offset[index] * direction[index] for index in range(3))
        # The block coordinate is its center; its near face is roughly 0.5
        # blocks closer. Permit only hits whose block starts beyond the player.
        return block_distance >= distance + 0.2

    def _is_grounded(self):
        if self.dy > 0:
            return False
        x, y, z = self.position
        probe_y = y - 0.05
        return self.collide((x, probe_y, z))[1] > probe_y + 1e-5

    def render(self, a):
        if self.is_dead:
            return
        glEnable(GL_TEXTURE_2D)
        if self.has_texture:
            glBindTexture(GL_TEXTURE_2D, self.tex_id)
        else:
            # Fallback: use a simple white texture (if we had one)
            # For now, we just skip texture binding
            pass

        glColor3f(1, 1, 1)
        glPushMatrix()
        glTranslatef(
            self.position[0], self.position[1] + self.GROUND_OFFSET,
            self.position[2],
        )
        glScalef(1, -1, 1)
        glScalef(self.MODEL_SCALE, self.MODEL_SCALE, self.MODEL_SCALE)
        glRotatef(self.rotation[1] + 180, 0, 1, 0)

        # Zombies hold their arms forward and swing their legs only while
        # moving. The old RubyDung bob offset also lifted the whole model more
        # than a block above its collision box.
        head_x = 0.0
        head_y = 0.0
        arm0_x = -math.pi / 2 + math.sin(self.time * 0.2312) * 0.05
        arm0_z = math.sin(self.time * 0.2312) * 0.05
        arm1_x = -math.pi / 2 + math.sin(self.time * 0.2812) * 0.05
        arm1_z = -math.sin(self.time * 0.2812) * 0.05
        leg0_x = math.cos(self.limb_swing) * 1.4 * self.limb_amount
        leg1_x = -leg0_x

        self._draw_cube(self.parts[0], head_x, head_y, 0)
        self._draw_cube(self.parts[1], 0, 0, 0)
        self._draw_cube(self.parts[2], arm0_x, 0, arm0_z)
        self._draw_cube(self.parts[3], arm1_x, 0, arm1_z)
        self._draw_cube(self.parts[4], leg0_x, 0, 0)
        self._draw_cube(self.parts[5], leg1_x, 0, 0)

        glPopMatrix()
        glDisable(GL_TEXTURE_2D)

    def _draw_cube(self, part, xRot=0, yRot=0, zRot=0):
        x, y, z, w, h, d, ox, oy, oz, texU, texV = part

        glPushMatrix()
        glTranslatef(ox, oy, oz)
        glRotatef(math.degrees(zRot), 0, 0, 1)
        glRotatef(math.degrees(yRot), 0, 1, 0)
        glRotatef(math.degrees(xRot), 1, 0, 0)

        x0, y0, z0 = x, y, z
        x1, y1, z1 = x + w, y + h, z + d

        v = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]

        polygons = [
            (5, 1, 2, 6, texU + d + w,     texV + d,     texU + d + w + d, texV + d + h),
            (0, 4, 7, 3, texU,             texV + d,     texU + d,         texV + d + h),
            (5, 4, 0, 1, texU + d,         texV,         texU + d + w,     texV + d),
            (2, 3, 7, 6, texU + d + w,     texV,         texU + d + w + w, texV + d),
            (1, 0, 3, 2, texU + d,         texV + d,     texU + d + w,     texV + d + h),
            (4, 5, 6, 7, texU + d + w + d, texV + d,     texU + d + w + d + w, texV + d + h),
        ]

        glBegin(GL_QUADS)
        for p in polygons:
            i0, i1, i2, i3, u0, v0, u1, v1 = p
            u0_n = u0 / self.tex_w if self.has_texture else 0
            v0_n = 1 - v0 / self.tex_h if self.has_texture else 0
            u1_n = u1 / self.tex_w if self.has_texture else 1
            v1_n = 1 - v1 / self.tex_h if self.has_texture else 1

            if not self.has_texture:
                glColor3f(0.5, 0.5, 0.5)  # grey fallback

            glTexCoord2f(u0_n, v0_n); glVertex3f(v[i0][0], v[i0][1], v[i0][2])
            glTexCoord2f(u1_n, v0_n); glVertex3f(v[i1][0], v[i1][1], v[i1][2])
            glTexCoord2f(u1_n, v1_n); glVertex3f(v[i2][0], v[i2][1], v[i2][2])
            glTexCoord2f(u0_n, v1_n); glVertex3f(v[i3][0], v[i3][1], v[i3][2])

            if not self.has_texture:
                glColor3f(1, 1, 1)  # reset
        glEnd()

        glPopMatrix()
