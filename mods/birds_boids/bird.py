"""Three-dimensional Reynolds bird and its small animated box model.

Only AI decisions query the spatial grid.  Rendering reads animation state but
never makes AI or flocking decisions.  Texture and OpenGL work is guarded by
Pyglet's headless option so constructing and simulating birds needs no images,
window, audio, or GL context.
"""

import math
import os
import random
import uuid

import pyglet

pyglet.options["shadow_window"] = False

from game.entity.Entity import Entity


ENTITY_ID = "birdsboids_bird"
TEXTURE_PATH = os.path.join(
    "mods_origin", "birds-boids-1.3.1+26.1", "assets", "birdsboids",
    "textures", "entity", "bird", "bird.png",
)
TAU = math.pi * 2.0


def _length(vector):
    return math.sqrt(sum(component * component for component in vector))


def _limit(vector, maximum):
    length = _length(vector)
    if length > maximum and length > 1e-12:
        scale = maximum / length
        return [component * scale for component in vector]
    return list(vector)


def _desired_velocity(direction, speed):
    length = _length(direction)
    if length <= 1e-12:
        return [0.0, 0.0, 0.0]
    scale = speed / length
    return [component * scale for component in direction]


def _steer(direction, velocity, speed, maximum_force):
    desired = _desired_velocity(direction, speed)
    return _limit([desired[index] - velocity[index] for index in range(3)], maximum_force)


def _finite_number(value, default=0.0):
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return result if math.isfinite(result) else float(default)


def _state_vector(value, default, dimensions=3):
    if not isinstance(value, (list, tuple)) or len(value) != dimensions:
        return list(default)
    result = []
    for component in value:
        try:
            number = float(component)
        except (TypeError, ValueError, OverflowError):
            return list(default)
        if not math.isfinite(number):
            return list(default)
        result.append(number)
    return result


def block_position(position):
    """Return the engine's centred-voxel coordinate for a world position."""
    return tuple(math.floor(float(component) + 0.5) for component in position)


def terrain_surface_y(scene, x, z, default=None):
    """Return the top of a terrain column without scanning the world's blocks.

    Loaded terrain's sky-height map is preferred.  The deterministic generator
    sampler is also available while chunks stream in.  ``default`` is returned
    when neither source knows the column; natural spawning passes no default and
    therefore never invents ground.
    """
    column = (math.floor(float(x) + 0.5), math.floor(float(z) + 0.5))
    cubes = getattr(scene, "cubes", None)
    sky_heights = getattr(cubes, "sky_heights", None)
    if sky_heights:
        try:
            height = sky_heights.get(column)
        except AttributeError:
            height = None
        if isinstance(height, (int, float)) and math.isfinite(float(height)):
            return float(height) + 0.5

    world = getattr(scene, "worldGen", None)
    sample_height = getattr(world, "sample_height", None)
    if callable(sample_height):
        try:
            height = sample_height(column[0], column[1])
        except (TypeError, ValueError, ArithmeticError):
            height = None
        if isinstance(height, (int, float)) and math.isfinite(float(height)):
            return float(height) + 0.5
    return default


class Bird(Entity):
    """A flying entity using separation, alignment and cohesion in full 3-D."""

    entity_id = ENTITY_ID
    TEXTURE_PATH = TEXTURE_PATH
    TEXTURE_SIZE = (64, 64)
    MODEL_SCALE = 0.0625

    # The engine scheduler is intentionally bypassed: its navigation scratch
    # state is two-dimensional.  This independent timer supplies staggered 3-D
    # decisions and, importantly, bounds spatial-grid queries to four per second.
    _uses_staggered_ai = False
    AI_INTERVAL = 0.25
    NEIGHBOUR_RADIUS = 8.0
    SEPARATION_RADIUS = 2.25
    MAX_NEIGHBOURS = 24

    MIN_SPEED = 1.6
    CRUISE_SPEED = 3.0
    MAX_SPEED = 5.0
    MAX_FORCE = 7.0
    SEPARATION_WEIGHT = 1.65
    ALIGNMENT_WEIGHT = 0.85
    COHESION_WEIGHT = 0.75
    WANDER_WEIGHT = 0.30
    ALTITUDE_WEIGHT = 1.4

    MIN_ALTITUDE = 4.5
    MAX_ALTITUDE = 13.0
    DEFAULT_ALTITUDE = 8.0
    MAX_FRAME_DT = 0.25

    # (x, y, z, width, height, depth, pivot x/y/z, texture u/v).  These
    # engine-specific boxes are an adaptation, not a dump of the Java model.
    BODY = (-3, -2, -4, 6, 4, 8, 0, 0, 0, 0, 0)
    HEAD = (-2.5, -5, -7, 5, 5, 5, 0, -1, -4, 0, 16)
    BEAK = (-1, -2.5, -9, 2, 1.5, 2, 0, -1, -4, 28, 16)
    WING_LEFT = (-3, -1, -3, 3, 1, 7, -2.5, 0, -1, 0, 25)
    WING_RIGHT = (0, -1, -3, 3, 1, 7, 2.5, 0, -1, 32, 25)
    TAIL = (-2, -1, 3, 4, 1, 5, 0, 0, 3, 24, 25)

    _texture_cache = {}
    _display_list_cache = {}

    def __init__(self, scene):
        # Entity normally receives the full Scene.  A small default also keeps
        # direct factory/headless harnesses spawn-safe without rendering setup.
        if getattr(scene, "allowEvents", None) is None:
            scene.allowEvents = {}
        super().__init__(scene)
        self.hp = 4.0
        self.width = 0.65
        self.height = 0.60
        self.pick_radius = 0.08
        self.speed = self.CRUISE_SPEED
        self.persistence_id = uuid.uuid4().hex
        self.natural = False

        angle = random.uniform(0.0, TAU)
        self.velocity = [
            math.sin(angle) * self.CRUISE_SPEED,
            random.uniform(-0.20, 0.20),
            math.cos(angle) * self.CRUISE_SPEED,
        ]
        self.acceleration = [0.0, 0.0, 0.0]
        self._wander = [0.0, 0.0, 0.0]
        self._decision_remaining = random.uniform(0.0, self.AI_INTERVAL)
        self._decision_elapsed = 0.0
        self.cruise_altitude = random.uniform(6.5, 10.0)
        self.ground_y = None
        self.age = 0.0
        self.flap_phase = random.uniform(0.0, TAU)
        self._feathers_dropped = False

        self.texture = None
        self.tex_id = None
        self.tex_w, self.tex_h = self.TEXTURE_SIZE
        self.has_texture = False
        self._texture_attempted = False
        self._face_velocity()

    # ------------------------------------------------------------------ AI
    def update(self, dt):
        if self.is_dead:
            return
        try:
            dt = float(dt)
        except (TypeError, ValueError, OverflowError):
            return
        if not math.isfinite(dt) or dt <= 0.0:
            return

        self.tick_combat(dt)
        self.age += dt
        self._decision_elapsed += dt
        self._decision_remaining -= dt
        if self._decision_remaining <= 0.0:
            self._make_ai_decision()
            self._decision_elapsed = 0.0
            # Preserve a small negative overshoot, but recover cleanly after a
            # long loading stall rather than issuing a burst of grid queries.
            self._decision_remaining = max(
                self.AI_INTERVAL * 0.25,
                self.AI_INTERVAL + self._decision_remaining,
            )

        move_dt = min(dt, self.MAX_FRAME_DT)
        for index in range(3):
            self.velocity[index] += self.acceleration[index] * move_dt
        self._limit_speed()
        self._move_without_gravity(move_dt)
        self._limit_speed()
        self._face_velocity()

        speed = _length(self.velocity)
        self.flap_phase = (self.flap_phase + move_dt * (9.0 + speed * 1.8)) % TAU

    def _make_ai_decision(self):
        neighbours = self._nearby_birds()
        separation, alignment, cohesion = self.reynolds_forces(neighbours)
        self._wander = _desired_velocity(
            [random.uniform(-1.0, 1.0) for _ in range(3)],
            self.WANDER_WEIGHT,
        )
        altitude = self._altitude_force()

        self.acceleration = [0.0, 0.0, 0.0]
        for force, weight in (
            (separation, self.SEPARATION_WEIGHT),
            (alignment, self.ALIGNMENT_WEIGHT),
            (cohesion, self.COHESION_WEIGHT),
        ):
            for index in range(3):
                self.acceleration[index] += force[index] * weight
        for index in range(3):
            self.acceleration[index] += self._wander[index] + altitude[index]
        self.acceleration = _limit(self.acceleration, self.MAX_FORCE)

    def _nearby_birds(self):
        """One bounded broadphase query per decision; never an all-pairs scan."""
        grid = getattr(self.gl, "entity_grid", None)
        query = getattr(grid, "query_radius", None)
        if not callable(query):
            return []
        try:
            candidates = query(self.position, self.NEIGHBOUR_RADIUS)
        except (AttributeError, TypeError, ValueError, ArithmeticError):
            return []

        radius_squared = self.NEIGHBOUR_RADIUS * self.NEIGHBOUR_RADIUS
        neighbours = []
        for other in candidates:
            if other is self or getattr(other, "is_dead", False):
                continue
            if getattr(other, "entity_id", None) != ENTITY_ID:
                continue
            position = getattr(other, "position", None)
            velocity = getattr(other, "velocity", None)
            if position is None or velocity is None:
                continue
            try:
                distance_squared = sum(
                    (float(position[index]) - self.position[index]) ** 2
                    for index in range(3)
                )
            except (TypeError, ValueError, IndexError, OverflowError):
                continue
            if distance_squared <= radius_squared:
                neighbours.append((distance_squared, other))
            if len(neighbours) >= self.MAX_NEIGHBOURS:
                break
        return [other for _, other in neighbours]

    def reynolds_forces(self, neighbours):
        """Return classic Reynolds separation, alignment and cohesion steering.

        Every vector retains its Y component.  Each rule seeks cruise speed and
        is converted to a bounded steering force by subtracting current velocity.
        """
        separation = [0.0, 0.0, 0.0]
        alignment = [0.0, 0.0, 0.0]
        centre = [0.0, 0.0, 0.0]
        count = 0
        separation_squared = self.SEPARATION_RADIUS * self.SEPARATION_RADIUS

        for other in neighbours:
            offset = [self.position[index] - other.position[index] for index in range(3)]
            distance_squared = sum(component * component for component in offset)
            if distance_squared <= 1e-12:
                # Coincident birds need a deterministic, non-zero 3-D separation.
                separation[0] += 1.0
                separation[1] += 0.25
            elif distance_squared <= separation_squared:
                for index in range(3):
                    separation[index] += offset[index] / distance_squared

            for index in range(3):
                alignment[index] += float(other.velocity[index])
                centre[index] += float(other.position[index])
            count += 1

        separation_force = _steer(
            separation, self.velocity, self.MAX_SPEED, self.MAX_FORCE,
        )
        if not count:
            return separation_force, [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]

        average_velocity = [component / count for component in alignment]
        centre = [component / count for component in centre]
        cohesion = [centre[index] - self.position[index] for index in range(3)]
        alignment_force = _steer(
            average_velocity, self.velocity, self.CRUISE_SPEED, self.MAX_FORCE,
        )
        cohesion_force = _steer(
            cohesion, self.velocity, self.CRUISE_SPEED, self.MAX_FORCE,
        )
        return separation_force, alignment_force, cohesion_force

    def _altitude_force(self):
        ground = terrain_surface_y(self.gl, self.position[0], self.position[2])
        if ground is None:
            self.ground_y = None
            return [0.0, 0.0, 0.0]

        # One look-ahead sample per decision climbs approaching hills instead of
        # reacting only after the bird is already inside the slope.
        ahead = terrain_surface_y(
            self.gl,
            self.position[0] + self.velocity[0] * 0.65,
            self.position[2] + self.velocity[2] * 0.65,
        )
        if ahead is not None:
            ground = max(ground, ahead)
        self.ground_y = ground

        altitude = self.position[1] - ground
        if altitude < self.MIN_ALTITUDE:
            vertical = self.MAX_FORCE
        elif altitude > self.MAX_ALTITUDE:
            vertical = -self.MAX_FORCE
        else:
            target = ground + max(
                self.MIN_ALTITUDE,
                min(self.MAX_ALTITUDE, self.cruise_altitude),
            )
            vertical = (target - self.position[1]) * self.ALTITUDE_WEIGHT
            vertical = max(-self.MAX_FORCE, min(self.MAX_FORCE, vertical))
        return [0.0, vertical, 0.0]

    def _limit_speed(self):
        speed = _length(self.velocity)
        if speed > self.MAX_SPEED and speed > 1e-12:
            scale = self.MAX_SPEED / speed
        elif 1e-12 < speed < self.MIN_SPEED:
            scale = self.MIN_SPEED / speed
        elif speed <= 1e-12:
            self.velocity = [0.0, 0.0, self.MIN_SPEED]
            return
        else:
            return
        self.velocity = [component * scale for component in self.velocity]

    def _position_blocked(self, position):
        cubes = getattr(self.gl, "cubes", None)
        collidable = getattr(cubes, "collidable", None)
        if not collidable:
            return False
        try:
            return block_position(position) in collidable
        except (TypeError, ValueError, OverflowError):
            return False

    def _move_without_gravity(self, dt):
        # Axis-separated movement prevents tunnelling through a voxel at normal
        # frame rates and turns a collision into a small, stable bounce.
        steps = max(1, int(math.ceil(dt / 0.05)))
        step_dt = dt / steps
        for _ in range(steps):
            for axis in range(3):
                displacement = self.velocity[axis] * step_dt
                if abs(displacement) <= 1e-12:
                    continue
                trial = list(self.position)
                trial[axis] += displacement
                if self._position_blocked(trial):
                    self.velocity[axis] *= -0.25
                    self.acceleration[axis] = 0.0
                else:
                    self.position = trial

    def _face_velocity(self):
        vx, vy, vz = self.velocity
        horizontal = math.hypot(vx, vz)
        if horizontal > 1e-9:
            self.rotation[1] = math.degrees(math.atan2(vx, vz)) % 360.0
            self.rotation[0] = -math.degrees(math.atan2(vy, horizontal))
        elif abs(vy) > 1e-9:
            self.rotation[0] = -90.0 if vy > 0.0 else 90.0

    # -------------------------------------------------------------- combat
    def get_hitbox(self):
        half_width = self.width * 0.5
        half_height = self.height * 0.5
        x, y, z = self.position
        return (
            x - half_width, y - half_height, z - half_width,
            x + half_width, y + half_height, z + half_width,
        )

    def get_visibility_bounds(self):
        x, y, z = self.position
        return (x - 0.8, y - 0.65, z - 0.8, x + 0.8, y + 0.65, z + 0.8)

    def knockback_from(self, attacker, strength=0.4):
        offset = [self.position[index] - attacker.position[index] for index in range(3)]
        distance = _length(offset)
        if distance <= 1e-9:
            return
        impulse = max(1.0, float(strength) * 8.0) / distance
        for index in range(3):
            self.velocity[index] += offset[index] * impulse
        self._limit_speed()

    def die(self):
        if self.is_dead:
            return
        if not self._feathers_dropped:
            self._feathers_dropped = True
            dropped = getattr(self.gl, "droppedBlock", None)
            add_block = getattr(dropped, "addBlock", None)
            if callable(add_block):
                add_block(
                    tuple(self.position),
                    "feather",
                    count=random.randint(1, 2),
                    velocity=(
                        random.uniform(-0.8, 0.8),
                        1.5,
                        random.uniform(-0.8, 0.8),
                    ),
                    pickup_delay=0.35,
                )
        super().die()

    # ---------------------------------------------------------- persistence
    def to_dict(self):
        """Return only JSON/pickle-safe builtin values."""
        return {
            "id": str(self.persistence_id),
            "position": [float(value) for value in self.position],
            "velocity": [float(value) for value in self.velocity],
            "rotation": [float(value) for value in self.rotation],
            "acceleration": [float(value) for value in self.acceleration],
            "hp": float(self.hp),
            "age": float(self.age),
            "flap_phase": float(self.flap_phase),
            "natural": bool(self.natural),
            "cruise_altitude": float(self.cruise_altitude),
            "decision_remaining": float(self._decision_remaining),
            "decision_elapsed": float(self._decision_elapsed),
        }

    def apply_state(self, data):
        if not isinstance(data, dict):
            return False
        self.position = _state_vector(data.get("position"), self.position)
        self.velocity = _state_vector(data.get("velocity"), self.velocity)
        self.rotation = _state_vector(data.get("rotation"), self.rotation)
        self.acceleration = _state_vector(data.get("acceleration"), self.acceleration)
        persistence_id = data.get("id")
        if isinstance(persistence_id, str) and 1 <= len(persistence_id) <= 64:
            self.persistence_id = persistence_id
        self.hp = max(0.1, min(20.0, _finite_number(data.get("hp"), self.hp)))
        self.age = max(0.0, _finite_number(data.get("age"), self.age))
        self.flap_phase = _finite_number(data.get("flap_phase"), self.flap_phase) % TAU
        self.natural = bool(data.get("natural", False))
        self.cruise_altitude = max(
            self.MIN_ALTITUDE,
            min(self.MAX_ALTITUDE, _finite_number(
                data.get("cruise_altitude"), self.DEFAULT_ALTITUDE,
            )),
        )
        self._decision_remaining = max(
            0.001,
            min(self.AI_INTERVAL, _finite_number(
                data.get("decision_remaining"), self.AI_INTERVAL,
            )),
        )
        self._decision_elapsed = max(
            0.0, _finite_number(data.get("decision_elapsed"), 0.0),
        )
        self._limit_speed()
        self._face_velocity()
        return True

    # --------------------------------------------------------------- render
    def _texture_filename(self):
        if os.path.isabs(self.TEXTURE_PATH) or os.path.isfile(self.TEXTURE_PATH):
            return self.TEXTURE_PATH
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return os.path.join(project_root, self.TEXTURE_PATH)

    def _ensure_texture(self):
        if self.has_texture or self._texture_attempted or pyglet.options["headless"]:
            return
        self._texture_attempted = True
        filename = self._texture_filename()
        cached = self._texture_cache.get(filename)
        if cached is None:
            try:
                # Deliberately inside non-headless code: strict headless imports
                # neither pyglet.image nor an image decoder.
                from pyglet import image as pyglet_image
                image = pyglet_image.load(filename)
                texture = image.get_texture()
                from OpenGL import GL
                GL.glBindTexture(GL.GL_TEXTURE_2D, texture.id)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
                cached = (texture, image.width, image.height)
                self._texture_cache[filename] = cached
            except Exception as error:
                print(f"Warning: could not load {filename} ({error})")
                return
        self.texture, self.tex_w, self.tex_h = cached
        self.tex_id = self.texture.id
        self.has_texture = True

    def render(self, dt=0.0):
        del dt  # Animation advances in update(), never in the render pass.
        if self.is_dead or pyglet.options["headless"]:
            return
        self._ensure_texture()
        if not self.has_texture:
            return

        from OpenGL import GL
        GL.glEnable(GL.GL_TEXTURE_2D)
        GL.glColor3f(1.0, 1.0, 1.0)
        GL.glPushMatrix()
        try:
            GL.glTranslatef(*self.position)
            GL.glRotatef(self.rotation[1] + 180.0, 0.0, 1.0, 0.0)
            GL.glRotatef(self.rotation[0], 1.0, 0.0, 0.0)
            GL.glScalef(1.0, -1.0, 1.0)
            GL.glScalef(self.MODEL_SCALE, self.MODEL_SCALE, self.MODEL_SCALE)
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex_id)
            self._draw_parts(GL)
        finally:
            GL.glPopMatrix()
            GL.glDisable(GL.GL_TEXTURE_2D)

    def _draw_parts(self, GL):
        self._draw_cube(GL, self.BODY)
        self._draw_cube(GL, self.HEAD)
        self._draw_cube(GL, self.BEAK)
        flap = math.sin(self.flap_phase) * 0.95
        self._draw_cube(GL, self.WING_LEFT, z_rotation=0.18 + flap)
        self._draw_cube(GL, self.WING_RIGHT, z_rotation=-0.18 - flap)
        self._draw_cube(GL, self.TAIL, x_rotation=-0.12)

    def _draw_cube(self, GL, part, x_rotation=0.0, z_rotation=0.0):
        x, y, z, width, height, depth, ox, oy, oz, tex_u, tex_v = part
        GL.glPushMatrix()
        try:
            GL.glTranslatef(ox, oy, oz)
            GL.glRotatef(math.degrees(z_rotation), 0.0, 0.0, 1.0)
            GL.glRotatef(math.degrees(x_rotation), 1.0, 0.0, 0.0)

            cache_key = (part, self.tex_w, self.tex_h)
            display_list = self._display_list_cache.get(cache_key)
            if display_list is None:
                x1, y1, z1 = x + width, y + height, z + depth
                vertices = (
                    (x, y, z), (x1, y, z), (x1, y1, z), (x, y1, z),
                    (x, y, z1), (x1, y, z1), (x1, y1, z1), (x, y1, z1),
                )
                polygons = (
                    (5, 1, 2, 6, tex_u + depth + width, tex_v + depth,
                     tex_u + 2 * depth + width, tex_v + depth + height),
                    (0, 4, 7, 3, tex_u, tex_v + depth,
                     tex_u + depth, tex_v + depth + height),
                    (5, 4, 0, 1, tex_u + depth, tex_v,
                     tex_u + depth + width, tex_v + depth),
                    (2, 3, 7, 6, tex_u + depth + width, tex_v,
                     tex_u + 2 * depth + width, tex_v + depth),
                    (1, 0, 3, 2, tex_u + depth, tex_v + depth,
                     tex_u + depth + width, tex_v + depth + height),
                    (4, 5, 6, 7, tex_u + 2 * depth + width, tex_v + depth,
                     tex_u + 2 * depth + 2 * width, tex_v + depth + height),
                )
                display_list = GL.glGenLists(1)
                GL.glNewList(display_list, GL.GL_COMPILE)
                GL.glBegin(GL.GL_QUADS)
                for i0, i1, i2, i3, u0, v0, u1, v1 in polygons:
                    u0n, u1n = u0 / self.tex_w, u1 / self.tex_w
                    v0n, v1n = 1.0 - v0 / self.tex_h, 1.0 - v1 / self.tex_h
                    GL.glTexCoord2f(u0n, v0n)
                    GL.glVertex3f(*vertices[i0])
                    GL.glTexCoord2f(u1n, v0n)
                    GL.glVertex3f(*vertices[i1])
                    GL.glTexCoord2f(u1n, v1n)
                    GL.glVertex3f(*vertices[i2])
                    GL.glTexCoord2f(u0n, v1n)
                    GL.glVertex3f(*vertices[i3])
                GL.glEnd()
                GL.glEndList()
                self._display_list_cache[cache_key] = display_list
            GL.glCallList(display_list)
        finally:
            GL.glPopMatrix()


__all__ = [
    "Bird", "ENTITY_ID", "TEXTURE_PATH", "block_position", "terrain_surface_y",
]
