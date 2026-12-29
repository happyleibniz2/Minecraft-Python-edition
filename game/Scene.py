# pyglet 2.x imports pyglet.window and creates a hidden shadow context when
# pyglet.gl is imported unless this is disabled first.  The game owns exactly
# one window/context and must not create a second one.
import pyglet
pyglet.options['shadow_window'] = False

import gc
import math
import threading

import numpy as np
import pyglet.image
from OpenGL.GLU import *
from OpenGL.error import GLError
from pyglet.gl import *
from OpenGL.GL import *
from functions import *
from game.Lighting.Light import Light
from game.Particles import Particles
from game.blocks.DestroyBlock import DestroyBlock
from game.blocks.droppedBlock import droppedBlock
from game.entity.Inventory import Inventory
from game.entity.SpatialGrid import SpatialGrid
from game.entity.AIScheduler import EntityAIScheduler
from game.world.Ambient import AmbientParticles
from game.world.Atmosphere import AtmosphereState
from game.world.Clouds import Clouds
from game.world.DayNightCycle import DayNightCycle
from game.world.Weather import WeatherSystem
from game.world.worldGenerator import worldGenerator
from game.blocks.CubeHandler import CubeHandler
from game.graphics import DisposableBatch, FixedFunctionVertexList, draw_vertices
from rendering.night_sky import NightSky
import logging
import settings as game_settings


class Scene:
    NEAR_PLANE = 0.25

    def __init__(self):
        print("Init Scene class...")
        logging.debug("Init Scene class...")

        self.WIDTH, self.HEIGHT = WIDTH, HEIGHT

        self.gui = None
        self.sound = None
        self.blockSound = None
        self.deathScreen = None
        self.player = None
        self.stuffBatch = None
        self.lookingAt = "Nothing"

        self.texture, self.block, self.texture_dir, self.inventory_textures = {}, {}, {}, {}
        self._asset_context = None
        self.fov = FOV
        self.updateEvents = []
        self.entity = []
        self.mod_entity_types = {}
        self.face_tiles = {}
        self.mod_alpha_textures = set()
        self.spawn_egg_items = {}
        self.mod_loader = None
        # Assigned by minecraft_main_program after the player/inventory exist.
        # Scene only drives its update; rendering happens after the HUD so the
        # overlay cannot cover it.
        self.touchControls = None
        self.show_hitboxes = False
        self._entity_occlusion = {}
        self._occlusion_cursor = 0
        self.entity_grid = SpatialGrid()
        self.ai_scheduler = EntityAIScheduler()
        self.skyColor = [128, 179, 255]
        self.panorama = {}
        self.water_overlay = None
        self.sun_texture = None
        self.moon_texture = None
        self.in_water = False

        self.resetScene()
        logging.debug("Scene base state initialized")

    def resetScene(self):
        previous_light = getattr(self, "light", None)
        if previous_light is not None:
            previous_light.close()
        previous_clouds = getattr(self, "clouds", None)
        if previous_clouds is not None and hasattr(previous_clouds, "close"):
            previous_clouds.close()
        previous_night_sky = getattr(self, "night_sky", None)
        if previous_night_sky is not None:
            previous_night_sky.close()
        previous_cubes = getattr(self, "cubes", None)
        if previous_cubes is not None and hasattr(previous_cubes, "close"):
            previous_cubes.close()
        previous_particles = getattr(self, "particles", None)
        if previous_particles is not None and hasattr(previous_particles, "clear"):
            previous_particles.clear()
        previous_dropped = getattr(self, "droppedBlock", None)
        if previous_dropped is not None and hasattr(previous_dropped, "clear"):
            previous_dropped.clear()
        previous_generator = getattr(self, "worldGen", None)
        if previous_generator is not None and hasattr(previous_generator, "_shutdown_executor"):
            previous_generator._shutdown_executor()
        for name in ("_sky_vertex_list", "_star_vertex_list", "_galaxy_vertex_list"):
            previous_list = getattr(self, name, None)
            if previous_list is not None and hasattr(previous_list, "delete"):
                previous_list.delete()
        self.entity.clear()
        self.updateEvents.clear()
        self.entity_grid.clear()
        self.ai_scheduler.clear()
        self._entity_occlusion.clear()
        self._occlusion_cursor = 0
        # Mod entity factories and their egg mappings survive world resets just
        # like the mod item/block registries. Re-registering them would duplicate
        # dozens of textures and event listeners for large content packs.
        self.allowEvents = {
            "movePlayer": True,
            "grabMouse": True,
            "keyboardAndMouse": True,
            "showCrosshair": True,
        }
        self.active_modal = None
        self.target_block = None
        self.view_zoom = 1.0
        if self.touchControls is not None:
            self.touchControls.reset()

        # Cached static sky geometry. Rebuilt lazily on first draw after a
        # world reset, because the star field depends on the fresh DayNightCycle.
        self._sky_vertex_list = None
        self._sky_t_values = ()
        self._sky_t_np = None
        self._star_vertex_list = None
        self._galaxy_vertex_list = None
        self._galaxy_intensity = None
        self._galaxy_blue = None
        # Tracks whether the current projection is the 3-D one.  ``draw`` is
        # normally reached right after ``updateScene`` already called
        # ``set3d``; skipping the duplicate matrix setup saves a handful of
        # GL calls every frame.
        self._in_3d = False

        self.clouds = Clouds(self)
        logging.debug("Scene clouds initialized")
        self.droppedBlock = droppedBlock(self)
        self.worldGen = worldGenerator(self, randint(434, 434343454))
        logging.debug("Scene world generator initialized")
        self.particles = Particles(self)
        self.destroy = DestroyBlock(self)
        logging.debug("Scene destroy overlay initialized")
        self.light = Light(self)
        self.dayNight = DayNightCycle()
        # Weather evolves the day/night ``weather_strength`` and renders rain,
        # snow and lightning. Created fresh per world so a reset starts clear.
        self.weather = WeatherSystem(self)
        # Unified breeze the world's moving parts share (clouds now, grass/rain/
        # water later). Updated each tick below; storms strengthen it.
        self.atmosphere = AtmosphereState()
        # Ambient biome particles (fireflies / leaves / dust) add atmosphere.
        self.ambient = AmbientParticles(self)
        # Post-processing (bloom/grading/vignette/god-rays/DoF/AO) compiles GL
        # shaders once and is reused across world resets; begin() re-sizes the
        # framebuffers and falls back to direct rendering when unavailable.
        if getattr(self, "post_process", None) is None:
            from rendering.postprocess import PostProcess
            self.post_process = PostProcess(self)
        self.night_sky = NightSky(self)
        self._enhanced_sky_drew = False
        logging.debug("Scene lighting and day/night initialized")

        self.drawCounter = 0
        self.genTime = 1
        self.startPlayerPos = [0, -9000, 0]
        if self.mod_loader is not None:
            self.mod_loader.post("world_reset", scene=self)

    def close(self):
        """Explicitly release workers, dynamic objects and owned GPU buffers."""
        for resource in (getattr(self, "light", None), getattr(self, "cubes", None),
                         getattr(self, "clouds", None), getattr(self, "night_sky", None),
                         getattr(self, "post_process", None),
                         getattr(self, "stuffBatch", None)):
            if resource is not None and hasattr(resource, "close"):
                resource.close()
            elif resource is not None and hasattr(resource, "dispose"):
                resource.dispose()
        generator = getattr(self, "worldGen", None)
        if generator is not None and hasattr(generator, "_shutdown_executor"):
            generator._shutdown_executor()
        for resource in (getattr(self, "particles", None), getattr(self, "droppedBlock", None)):
            if resource is not None and hasattr(resource, "clear"):
                resource.clear()
        for name in ("_sky_vertex_list", "_star_vertex_list", "_galaxy_vertex_list", "reticle"):
            resource = getattr(self, name, None)
            if resource is not None and hasattr(resource, "delete"):
                resource.delete()
            setattr(self, name, None)
        white_tex = getattr(self, "_builtin_white_tex", None)
        if white_tex is not None:
            try:
                glDeleteTextures(1, (GLuint * 1)(white_tex.value))
            except Exception:
                logging.exception("Failed deleting built-in player texture")
            self._builtin_white_tex = None

    def loadPanoramaTextures(self):
        print("Loading panorama textures...")
        panorama_path = ""
        panorama_file = os.path.join("assets", "Minecraft", "panorama.txt")
        if os.path.exists(panorama_file):
            with open(panorama_file, "r", encoding="utf-8") as panorama_handle:
                panorama_path = panorama_handle.read().strip().rstrip("/\\")
        if not panorama_path:
            panorama_path = os.path.join("assets", "Minecraft", "textures", "gui", "title", "background", "120x")
        panorama_path = panorama_path if os.path.isabs(panorama_path) else os.path.join(os.getcwd(), panorama_path)

        if not os.path.isdir(panorama_path):
            raise FileNotFoundError(f"Panorama directory not found: {panorama_path}")

        image_files = [
            i for i in sorted(os.listdir(panorama_path))
            if os.path.isfile(os.path.join(panorama_path, i)) and i.lower().endswith((".png", ".jpg", ".jpeg"))
        ]
        if len(image_files) < 6:
            raise ValueError(f"Panorama requires six images: {panorama_path}")

        panorama = {}
        for e, i in enumerate(image_files[:6]):
            image_path = os.path.join(panorama_path, i)
            texture = pyglet.image.load(image_path).get_texture()
            panorama[e] = pyglet.graphics.TextureGroup(texture)
            glBindTexture(texture.target, texture.id)
            glTexParameteri(texture.target, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
            glTexParameteri(texture.target, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE)
            glTexParameteri(texture.target, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE)
        self.panorama = panorama
        logging.debug("Loaded %d panorama textures", len(panorama))

    def vertexList(self):
        previous=getattr(self,'reticle',None)
        if previous is not None: previous.delete()
        x, y, w, h = self.WIDTH / 2, self.HEIGHT / 2, self.WIDTH, self.HEIGHT
        self.reticle = FixedFunctionVertexList(
            4,
            ('v2f', (x - 10, y, x + 10, y, x, y - 10, x, y + 10)),
            ('c3f', (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        )

    def initScene(self):
        print("Init OpenGL scene...")
        logging.debug("initializing OpenGL Renderer")
        glClearColor(0.5, 0.7, 1, 1)
        glClearDepth(1.0)
        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LESS)
        glShadeModel(GL_SMOOTH)
        glEnable(GL_ALPHA_TEST)
        glAlphaFunc(GL_GREATER, 0.1)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        glEnable(GL_FOG)
        glHint(GL_FOG_HINT, GL_DONT_CARE)
        glFogi(GL_FOG_MODE, GL_LINEAR)
        glEnable(GL_TEXTURE_2D)
        self.setAntialiasing(game_settings.ANTI_ALIASING)

        # A world change keeps the same window and texture registries. Avoid
        # decoding every PNG, uploading atlases and baking spawn eggs again.
        if self._asset_context is not pyglet.gl.current_context:
            load_textures(self)
            self.loadPanoramaTextures()
            self._asset_context=pyglet.gl.current_context
        self.vertexList()

        if self.stuffBatch is not None and hasattr(self.stuffBatch, "dispose"):
            self.stuffBatch.dispose()
        self.stuffBatch = DisposableBatch()

        self.player.inventory = Inventory(self)
        self.cubes = CubeHandler(
            None,
            self.block,
            None,
            tuple({'leaves_taiga', 'leaves_oak', 'tall_grass', 'nocolor', 'sapling',
                   'torch', 'glass', 'wire', 'lever', 'button'} | self.mod_alpha_textures),
            self
        )
        logging.debug("Scene cube handler initialized")
        self.light.initialize()
        logging.debug("Scene lighting shaders initialized")

        self.set3d()
        logging.debug("Scene OpenGL state initialized")

    def set2d(self):
        # UI quads and glyphs share Z=0. Keeping GL_LESS active lets the first
        # background pixel reject every later button/text pixel at equal depth.
        self._in_3d = False
        glDisable(GL_DEPTH_TEST)
        glDepthMask(GL_FALSE)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        gluOrtho2D(0, self.WIDTH, 0, self.HEIGHT)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()

    def set3d(self):
        self._in_3d = True
        glEnable(GL_DEPTH_TEST)
        glDepthMask(GL_TRUE)
        glDepthFunc(GL_LESS)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        # Compose optical zoom with the existing sprint FOV; never feed the
        # zoomed projection back into player physics.
        factor = getattr(self, 'view_zoom', 1.0)
        fov = self.fov / factor  # Zoomify CameraMixin divides the calculated FOV in degrees.
        horizon=getattr(self,'distant_terrain',None)
        far=max(RENDER_DISTANCE,horizon.radius*2) if horizon and horizon.enabled else RENDER_DISTANCE
        gluPerspective(fov, (self.WIDTH / self.HEIGHT), self.NEAR_PLANE, far)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()

    def resizeCGL(self, w, h, changeRes=True):
        if changeRes:
            self.WIDTH = w
            self.HEIGHT = h
        self.vertexList()
        glViewport(0, 0, w, h)

    def drawPanorama(self):
        """Draw a Minecraft-style cubemap centered on the camera."""
        if len(self.panorama) < 6:
            print("Warning: Not all panorama textures loaded.")
            return

        size = 1
        faces = (
            ((-size, -size, -size), ( size, -size, -size), ( size,  size, -size), (-size,  size, -size)),
            (( size, -size, -size), ( size, -size,  size), ( size,  size,  size), ( size,  size, -size)),
            (( size, -size,  size), (-size, -size,  size), (-size,  size,  size), ( size,  size,  size)),
            ((-size, -size,  size), (-size, -size, -size), (-size,  size, -size), (-size,  size,  size)),
            ((-size,  size, -size), ( size,  size, -size), ( size,  size,  size), (-size,  size,  size)),
            ((-size, -size,  size), ( size, -size,  size), ( size, -size, -size), (-size, -size, -size)),
        )
        tex_coords = ((0, 0), (1, 0), (1, 1), (0, 1))

        glPushAttrib(GL_ENABLE_BIT | GL_DEPTH_BUFFER_BIT | GL_TEXTURE_BIT | GL_CURRENT_BIT)
        try:
            glDisable(GL_DEPTH_TEST)
            glDepthMask(GL_FALSE)
            glDisable(GL_FOG)
            glDisable(GL_BLEND)
            glDisable(GL_CULL_FACE)
            glEnable(GL_TEXTURE_2D)
            glColor4f(1, 1, 1, 1)

            for i, vertices in enumerate(faces):
                glBindTexture(GL_TEXTURE_2D, self.panorama[i].texture.id)
                glBegin(GL_QUADS)
                for (u, v), (x, y, z) in zip(tex_coords, vertices):
                    glTexCoord2f(u, v)
                    glVertex3f(x, y, z)
                glEnd()
        finally:
            glPopAttrib()

    def genWorld(self):
        self.drawCounter += 1
        player = self.player
        held = getattr(player, 'waiting_for_terrain', False)
        # Bedrock-style adaptive generation: the world must stay ahead of the
        # player so even very fast movers never reach an ungenerated frontier.
        # Run every frame while stalled at that frontier or sprinting well past
        # the normal cap, and scale the per-frame publish budget to how badly
        # the world needs to catch up. Normal walking keeps the small budget so
        # the frame rate is untouched.
        speed = math.hypot(getattr(player, 'velocity_x', 0.0),
                           getattr(player, 'velocity_z', 0.0))
        fast = speed > 8.0
        if self.drawCounter > self.genTime or held or fast:
            self.drawCounter = 0
            if self.genTime <= 1:
                # Initial world load: drain as fast as the (zero) budget allows.
                chunks, blocks, budget = 8, 1024, 0
            elif held:
                # Stall catch-up: publish terrain aggressively so the player is
                # released from the frontier instead of hovering at the edge.
                chunks, blocks, budget = 4, 1024, 0.004
            elif fast:
                # Speed lookahead: keep the frontier ahead of a fast mover.
                chunks, blocks, budget = 2, 512, 0.002
            else:
                chunks, blocks, budget = 1, 256, game_settings.CHUNK_STREAM_BUDGET
            result = self.worldGen.genChunk(
                player,
                max_chunks_per_call=chunks,
                max_blocks_per_call=blocks,
                time_budget=budget,
            )
            return bool(result[0] or result[1])
        return False

    def updateScene(self, dt):
        generated_world = self.genWorld()
        self.view_zoom = 1.0
        if self.mod_loader is not None and self.mod_loader.events.listeners.get('camera_zoom'):
            for value in self.mod_loader.post('camera_zoom', scene=self, dt=dt):
                if isinstance(value, (int, float)) and math.isfinite(value):
                    self.view_zoom = max(1.0, min(500.0, value))

        self.dayNight.update(dt)
        # Weather owns the rain/snow/thunder cycle and drives the single
        # weather_strength value the clouds, lighting shader and night sky read.
        weather = getattr(self, "weather", None)
        weather_strength = 0.0
        if weather is not None:
            weather.update(dt, self)
            weather_strength = weather.strength
            self.dayNight.set_weather(weather.strength)
        # The shared breeze advances with the weather folded in, so storms
        # strengthen clouds, (later) rain slant and grass sway together.
        atmosphere = getattr(self, "atmosphere", None)
        if atmosphere is not None:
            atmosphere.update(dt, weather_strength)
        ambient = getattr(self, "ambient", None)
        if ambient is not None:
            ambient.update(dt, self)
        self.clouds.set_weather(self.dayNight.weather_strength)
        self.light.set_weather(self.dayNight.weather_strength)
        self.light.set_sky_brightness(self.dayNight.sky_brightness)
        self.skyColor = [round(component * 255) for component in self.dayNight.sky_color]

        self.cubes.process_block_updates()
        self.cubes.update_redstone(dt)
        self.cubes.update_fluids(dt)
        self.light.update(dt)
        if not generated_world or self.player.waiting_for_terrain:
            self.cubes.rebuild_dirty_chunks(self.player.position)
        self.in_water = roundPos(self.player.position) in self.cubes.fluids

        if self.in_water:
            fog = self.cubes.get_water_color(roundPos(self.player.position), fog=True)
            fog_color = (fog[0] / 255, fog[1] / 255, fog[2] / 255)
            glFogfv(GL_FOG_COLOR, (GLfloat * 4)(*fog_color, 1))
            glFogf(GL_FOG_START, 0)
            glFogf(GL_FOG_END, 24)
            self.light.set_environment(fog_color, 0, 24)
        else:
            fog = self.dayNight.fog_color
            glFogfv(GL_FOG_COLOR, (GLfloat * 4)(fog[0], fog[1], fog[2], 1))
            glFogf(GL_FOG_START, 10)
            horizon=getattr(self,'distant_terrain',None)
            fog_end=horizon.radius if horizon and horizon.enabled else 64
            glFogf(GL_FOG_END, fog_end)
            self.light.set_environment(fog, 10, fog_end)

        self.set3d()
        glClearColor(self.skyColor[0] / 255, self.skyColor[1] / 255, self.skyColor[2] / 255, 1)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glLoadIdentity()

        # Touch actions are applied before physics so joystick/look input is
        # consumed by this tick's player update.
        if self.touchControls is not None:
            self.touchControls.update(dt)

        self.player.update(dt)

        self.clouds.update(dt)
        self.droppedBlock.update(dt)

        self.ai_scheduler.update(self.entity, self.player.position, dt)
        for i in self.entity[:]:
            i.update(dt)
        # sync() updates every live membership and prunes removed entities. A
        # second update inside the loop duplicated bounds/cell work each frame.
        self.entity_grid.sync(self.entity)

        if self.mod_loader is not None:
            self.mod_loader.post("client_tick", scene=self, dt=dt)

        blockByVec = self.cubes.hitTest(self.player.position, self.player.get_sight_vector())
        self.target_block = blockByVec[0]
        if blockByVec[0]:
            self.destroy.drawDestroy(*blockByVec[0])
            glPolygonMode(GL_FRONT_AND_BACK, GL_LINE)
            glColor3d(0, 0, 0)
            draw_vertices(GL_QUADS, flatten(cube_vertices(blockByVec[0], 0.51)))
            glPolygonMode(GL_FRONT_AND_BACK, GL_FILL)
            glColor3d(1, 1, 1)
            self.lookingAt = f"{blockByVec[0][0]} {blockByVec[0][1]} {blockByVec[0][2]} " \
                             f"({self.cubes.cubes[blockByVec[0]].name})"
        else:
            self.lookingAt = "Nothing"

        glColor3d(1, 1, 1)
        self.draw(dt)

        # UI must be last: drawing modal windows before the 3D pass allowed
        # the sun, moon and world to overwrite inventory/menu pixels.
        self.blockSound.pickUpAlreadyPlayed = False

        for i in self.updateEvents[:]:
            i()

    def draw(self, dt=0.0):
        # Additive visual-style dispatch. Original returns False and continues
        # through the unchanged compatibility renderer below.
        style_manager = getattr(self, "visual_style_manager", None)
        if style_manager is not None and style_manager.render_scene(self, dt):
            return
        if not getattr(self, "_in_3d", False):
            self.set3d()
        glLoadIdentity()
        self.player.updateView()

        self.renderShadowMap()
        # Wrap the 3D world in the post-process FBO when any effect is enabled.
        # begin() returns False (render straight to screen) when effects are off
        # or the GL 3.3 context/shaders are unavailable, so this is a no-op on
        # the compatibility path and on any graceful fallback.
        post = getattr(self, "post_process", None)
        post_active = post is not None and post.begin()
        try:
            self.light.begin_render()
            try:
                if self.mod_loader is not None and self.mod_loader.events.listeners.get('terrain_pass') and self.light.enabled:
                    # begin_render just installed the light program. Avoid a GL
                    # state readback every frame when no external pack is active.
                    switched = self.mod_loader.post('terrain_pass', scene=self)
                    try:
                        self.cubes.render(self.player.position)
                    finally:
                        if any(switched):
                            glUseProgram(self.light.shader or 0)
                else:
                    self.cubes.render(self.player.position)

                for entity in self._visible_entities():
                    entity.render(dt)
            finally:
                self.light.end_render()

            # Sky and clouds are behind the opaque world. Drawing them at far depth
            # after terrain lets early-Z reject covered pixels before their costly
            # fragment shaders run. Water is still drawn afterwards, so reflections
            # and transparency retain the same background.
            if self.mod_loader is not None: self.mod_loader.post('distant_terrain',scene=self,dt=dt)
            self.drawSky()
            self.clouds.render(self.player, self.dayNight)

            self.light.begin_render()
            try:
                self.cubes.render_water()
                self.particles.drawParticles(dt)
                weather = getattr(self, "weather", None)
                if weather is not None:
                    weather.render(self)
                ambient = getattr(self, "ambient", None)
                if ambient is not None:
                    ambient.render(self)

                try:
                    self.stuffBatch.draw()
                except (pyglet.gl.lib.GLException, GLError):
                    logging.exception("GL batch draw failed while rendering scene")
                if self.mod_loader is not None:
                    self.mod_loader.post("render_world", scene=self, dt=dt)
                if self.player.cameraType != 1:
                    # Mod models win; the built-in figure is the fallback.
                    self.render_third_person_player(dt)
            finally:
                self.light.end_render()
            # Reset, not dispose: reusing the same batch keeps Pyglet's shared
            # vertex domains (and their GPU buffers) alive between frames.
            self.stuffBatch.reset()
        finally:
            if post_active:
                post.end()

        if self.show_hitboxes:
            self.drawEntityHitboxes()

        self.set2d()
        self.player.renderHeldItem()
        if self.in_water:
            self.drawWaterOverlay()
        if getattr(self.player, "hurt_time", 0) > 0:
            self.drawDamageOverlay()
        weather = getattr(self, "weather", None)
        if weather is not None and getattr(weather, "lightning", 0.0) > 0.01:
            self.drawLightningFlash()
        if self.mod_loader is not None:
            self.mod_loader.post("render_hud", scene=self, dt=dt)

    def drawPaused(self):
        """Redraw the frozen world behind a menu without ticking simulation."""
        self.set3d()
        glClearColor(self.skyColor[0] / 255, self.skyColor[1] / 255, self.skyColor[2] / 255, 1)
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glLoadIdentity()
        self.droppedBlock.render()
        self.draw(0.0)

    def setAntialiasing(self, enabled):
        """Toggle multisample anti-aliasing on the active framebuffer."""
        samples = int(glGetIntegerv(GL_SAMPLES))
        if enabled and samples > 0:
            glEnable(GL_MULTISAMPLE)
            return True
        glDisable(GL_MULTISAMPLE)
        return False

    def _ensure_sky_geometry(self):
        if self._sky_vertex_list is not None:
            return
        radius = 90.0
        rings, segments = 10, 40
        vertices, t_values = [], []
        for ring in range(rings):
            t0 = ring / rings
            t1 = (ring + 1) / rings
            a0 = t0 * math.pi / 2
            a1 = t1 * math.pi / 2
            y0, y1 = math.sin(a0) * radius, math.sin(a1) * radius
            r0, r1 = math.cos(a0) * radius, math.cos(a1) * radius
            for segment in range(segments):
                s0 = segment / segments * math.tau
                s1 = (segment + 1) / segments * math.tau
                c0, sn0 = math.cos(s0), math.sin(s0)
                c1, sn1 = math.cos(s1), math.sin(s1)
                # Lower triangle
                vertices += (c0 * r0, y0, sn0 * r0,
                             c0 * r1, y1, sn0 * r1,
                             c1 * r1, y1, sn1 * r1)
                t_values += (t0, t1, t1)
                # Upper triangle
                vertices += (c0 * r0, y0, sn0 * r0,
                             c1 * r1, y1, sn1 * r1,
                             c1 * r0, y0, sn1 * r0)
                t_values += (t0, t1, t0)
        count = len(vertices) // 3
        self._sky_t_values = t_values
        self._sky_t_np = np.asarray(t_values, dtype=np.float32)
        self._sky_vertex_list = FixedFunctionVertexList(
            count,
            ('v3f/static', tuple(vertices)),
            ('c3f/dynamic', tuple([0.0] * (count * 3))),
        )

    def _ensure_star_geometry(self):
        if self._star_vertex_list is not None:
            return
        stars = self.dayNight.stars
        galaxy = self.dayNight.galaxy_stars
        radius = 80.0

        star_vs, star_cs = [], []
        for sx, sy, sz in stars:
            star_vs += (sx * radius, sy * radius, sz * radius)
            star_cs += (1.0, 1.0, 1.0, 1.0)
        self._star_vertex_list = FixedFunctionVertexList(
            len(stars),
            ('v3f/static', tuple(star_vs)),
            ('c4f/dynamic', tuple(star_cs)),
        )

        galaxy_vs, galaxy_cs = [], []
        for sx, sy, sz, intensity, blue in galaxy:
            galaxy_vs += (sx * radius, sy * radius, sz * radius)
            galaxy_cs += (0.72 * intensity, 0.78 * intensity,
                          blue * intensity, intensity)
        self._galaxy_vertex_list = FixedFunctionVertexList(
            len(galaxy),
            ('v3f/static', tuple(galaxy_vs)),
            ('c4f/dynamic', tuple(galaxy_cs)),
        )
        # Keep the per-star modulation factors around so the night-sky color
        # pass is a couple of NumPy multiplies instead of a Python loop over
        # 420 stars every frame.
        self._galaxy_intensity = np.asarray(
            [star[3] for star in galaxy], dtype=np.float32)
        self._galaxy_blue = np.asarray(
            [star[4] for star in galaxy], dtype=np.float32)

    def drawSky(self):
        """Draw the enhanced procedural sky, retaining the legacy fallback."""
        self._enhanced_sky_drew = False
        night_sky = getattr(self, "night_sky", None)
        if night_sky is not None and night_sky.render(self.player, self.dayNight):
            self._enhanced_sky_drew = True
        else:
            self.drawAtmosphereSky()
        self.drawCelestialSky()

    def drawCelestialSky(self):
        """Draw the moving sun, moon and legacy fallback stars."""
        px, py, pz = self.player.position
        radius = 80
        sun_angle = self.dayNight.sun_angle

        glPushAttrib(GL_ENABLE_BIT | GL_DEPTH_BUFFER_BIT | GL_CURRENT_BIT | GL_POINT_BIT)
        try:
            glDisable(GL_TEXTURE_2D)
            glDisable(GL_FOG)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDepthMask(GL_FALSE)
            glEnable(GL_POINT_SMOOTH)

            if self.dayNight.star_brightness > 0 and not self._enhanced_sky_drew:
                self._ensure_star_geometry()
                brightness = self.dayNight.star_brightness
                star_count = len(self.dayNight.stars)
                self._star_vertex_list.colors = tuple([brightness] * (star_count * 4))
                glPointSize(1.6)
                glPushMatrix()
                glTranslatef(px, py, pz)
                self._star_vertex_list.draw(GL_POINTS)

                galaxy_colors = np.empty((self._galaxy_intensity.size, 4),
                                         dtype=np.float32)
                alpha = brightness * self._galaxy_intensity
                galaxy_colors[:, 0] = alpha * 0.72
                galaxy_colors[:, 1] = alpha * 0.78
                galaxy_colors[:, 2] = alpha * self._galaxy_blue
                galaxy_colors[:, 3] = alpha
                self._galaxy_vertex_list.colors = galaxy_colors.ravel().tolist()
                glPointSize(1.2)
                self._galaxy_vertex_list.draw(GL_POINTS)
                glPopMatrix()

            # TextureGroup binds on unit 0; select it before enabling the
            # target in case the lighting pass left another unit active.
            glActiveTexture(GL_TEXTURE0)
            glEnable(GL_TEXTURE_2D)
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glColor4f(1, 1, 1, 1)
            glPushMatrix()
            glTranslatef(px, py, pz)
            glRotatef(math.degrees(sun_angle) - 90, 1, 0, 0)

            if self.sun_texture is not None:
                self._drawCelestialQuad(self.sun_texture, radius, 8.0, (0, 0, 1, 1))

            if self.moon_texture is not None:
                phase = self.dayNight.moon_phase
                column, row = phase % 4, phase // 4
                u0, u1 = column / 4, (column + 1) / 4
                v1, v0 = 1 - row / 2, 1 - (row + 1) / 2
                self._drawCelestialQuad(self.moon_texture, -radius, 6.0, (u0, v0, u1, v1))

            glPopMatrix()
        finally:
            glDepthMask(GL_TRUE)
            glPopAttrib()

    def drawAtmosphereSky(self):
        """Draw a smooth horizon-to-zenith atmospheric gradient dome.

        The geometry is precomputed once into a static vertex list; only the
        vertex colors change per frame, which removes ~800 immediate-mode
        vertices from the per-frame path.
        """
        self._ensure_sky_geometry()
        horizon = self.dayNight.horizon_color
        zenith = self.dayNight.zenith_color
        hr, hg, hb = horizon
        dr, dg, db = zenith[0] - hr, zenith[1] - hg, zenith[2] - hb
        t = self._sky_t_np
        colors = np.empty((t.size, 3), dtype=np.float32)
        colors[:, 0] = hr + dr * t
        colors[:, 1] = hg + dg * t
        colors[:, 2] = hb + db * t
        self._sky_vertex_list.colors = colors.ravel().tolist()

        px, py, pz = self.player.position
        glPushAttrib(GL_ENABLE_BIT | GL_DEPTH_BUFFER_BIT | GL_CURRENT_BIT)
        try:
            glDisable(GL_TEXTURE_2D)
            glDisable(GL_FOG)
            glEnable(GL_DEPTH_TEST)
            glDepthFunc(GL_LEQUAL)
            glDisable(GL_BLEND)
            glDepthMask(GL_FALSE)
            glPushMatrix()
            glTranslatef(px, py, pz)
            self._sky_vertex_list.draw(GL_TRIANGLES)
            glPopMatrix()
        finally:
            glDepthMask(GL_TRUE)
            glPopAttrib()

    @staticmethod
    def _drawCelestialQuad(texture_group, height, size, uv):
        u0, v0, u1, v1 = uv
        texture_group.set_state_recursive()
        glBegin(GL_QUADS)
        glTexCoord2f(u0, v0); glVertex3f(-size, height, -size)
        glTexCoord2f(u1, v0); glVertex3f(size, height, -size)
        glTexCoord2f(u1, v1); glVertex3f(size, height, size)
        glTexCoord2f(u0, v1); glVertex3f(-size, height, size)
        glEnd()
        texture_group.unset_state_recursive()

    def drawWaterOverlay(self):
        texture_group = getattr(self, "water_overlay", None)
        if texture_group is None:
            return
        color = self.cubes.get_water_color(roundPos(self.player.position))
        glPushAttrib(GL_ENABLE_BIT | GL_COLOR_BUFFER_BIT | GL_CURRENT_BIT | GL_DEPTH_BUFFER_BIT)
        try:
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glDepthMask(GL_FALSE)
            glColor4f(color[0] / 255, color[1] / 255, color[2] / 255, 0.45)
            # pyglet 2.x TextureGroup only binds; keep the target enabled for
            # this immediate-mode overlay.  TextureGroup selects unit 0, so
            # select it before enabling the target.
            glActiveTexture(GL_TEXTURE0)
            glEnable(GL_TEXTURE_2D)
            texture_group.set_state_recursive()
            glBegin(GL_QUADS)
            glTexCoord2f(0, 0); glVertex2f(0, 0)
            glTexCoord2f(4, 0); glVertex2f(self.WIDTH, 0)
            glTexCoord2f(4, 3); glVertex2f(self.WIDTH, self.HEIGHT)
            glTexCoord2f(0, 3); glVertex2f(0, self.HEIGHT)
            glEnd()
            texture_group.unset_state_recursive()
        finally:
            glPopAttrib()

    def drawDamageOverlay(self):
        """Brief red vignette-style flash while player hurt immunity is active."""
        alpha = min(0.32, self.player.hurt_time / 0.5 * 0.32)
        glPushAttrib(GL_ENABLE_BIT | GL_COLOR_BUFFER_BIT | GL_CURRENT_BIT)
        try:
            glDisable(GL_TEXTURE_2D)
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glColor4f(0.72, 0.02, 0.02, alpha)
            glBegin(GL_QUADS)
            glVertex2f(0, 0)
            glVertex2f(self.WIDTH, 0)
            glVertex2f(self.WIDTH, self.HEIGHT)
            glVertex2f(0, self.HEIGHT)
            glEnd()
        finally:
            glPopAttrib()

    def drawLightningFlash(self):
        """Quick white flash while a thunderstorm lightning strike decays."""
        weather = getattr(self, "weather", None)
        flash = max(0.0, min(1.0, getattr(weather, "lightning", 0.0)))
        if flash <= 0.01:
            return
        glPushAttrib(GL_ENABLE_BIT | GL_COLOR_BUFFER_BIT | GL_CURRENT_BIT)
        try:
            glDisable(GL_TEXTURE_2D)
            glEnable(GL_BLEND)
            glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
            glColor4f(0.92, 0.95, 1.0, min(0.55, flash * 0.55))
            glBegin(GL_QUADS)
            glVertex2f(0, 0)
            glVertex2f(self.WIDTH, 0)
            glVertex2f(self.WIDTH, self.HEIGHT)
            glVertex2f(0, self.HEIGHT)
            glEnd()
        finally:
            glPopAttrib()

    def drawEntityHitboxes(self):
        """Minecraft F3+B-style entity AABBs and facing vectors."""
        glPushAttrib(GL_ENABLE_BIT | GL_CURRENT_BIT | GL_LINE_BIT | GL_DEPTH_BUFFER_BIT)
        try:
            glDisable(GL_TEXTURE_2D)
            glDisable(GL_BLEND)
            glLineWidth(2)
            for entity in self.entity:
                if getattr(entity, "is_dead", False):
                    continue
                x0, y0, z0, x1, y1, z1 = entity.get_hitbox()
                corners = (
                    (x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1),
                    (x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1),
                )
                edges = (
                    (0, 1), (1, 2), (2, 3), (3, 0),
                    (4, 5), (5, 6), (6, 7), (7, 4),
                    (0, 4), (1, 5), (2, 6), (3, 7),
                )
                glColor3f(1, 1, 1)
                glBegin(GL_LINES)
                for start, end in edges:
                    glVertex3f(*corners[start])
                    glVertex3f(*corners[end])
                glEnd()

                yaw = math.radians(entity.rotation[1])
                center_y = (y0 + y1) / 2
                glColor3f(0.1, 0.4, 1.0)
                glBegin(GL_LINES)
                glVertex3f(entity.position[0], center_y, entity.position[2])
                glVertex3f(entity.position[0] + math.sin(yaw), center_y,
                           entity.position[2] + math.cos(yaw))
                glEnd()
        finally:
            glPopAttrib()

    def renderShadowMap(self):
        """Render terrain, entities and block entities from the moving light."""
        if not self.light.should_update_shadow(self.player.position, self.dayNight.light_direction):
            return
        if not self.light.begin_shadow_pass(self.player.position, self.dayNight.light_direction):
            return
        world_batch = self.stuffBatch
        shadow_entity_batch = DisposableBatch()
        self.stuffBatch = shadow_entity_batch
        try:
            self.cubes.render_shadow(self.player.position, self.light.SHADOW_RADIUS * 2.0)

            entity_shadow_distance = (self.light.SHADOW_RADIUS * 2.0) ** 2
            grid = getattr(self, "entity_grid", None)
            entities = (grid.query_radius(self.player.position, self.light.SHADOW_RADIUS * 2.0)
                        if grid is not None else self.entity)
            for entity in entities:
                dx = entity.position[0] - self.player.position[0]
                dy = entity.position[1] - self.player.position[1]
                dz = entity.position[2] - self.player.position[2]
                if (not getattr(entity, "is_dead", False)
                        and dx * dx + dy * dy + dz * dz <= entity_shadow_distance):
                    entity.render(0)

            try:
                world_batch.draw()
                shadow_entity_batch.draw()
            except pyglet.gl.lib.GLException:
                logging.exception("Block entity shadow pass failed")

            if game_settings.PLAYER_SHADOWS and not self.player.is_spectator:
                self.drawPlayerShadowCaster()
        finally:
            self.stuffBatch = world_batch
            shadow_entity_batch.dispose()
            self.light.end_shadow_pass()

    def drawPlayerShadowCaster(self):
        """Simple player-sized depth proxy used only by the shadow map."""
        x, y, z = self.player.position
        x0, x1 = x - 0.3, x + 0.3
        y0 = y - getattr(self.player, "FEET_OFFSET", 1.62)
        y1 = y0 + getattr(self.player, "HEIGHT", 1.8)
        z0, z1 = z - 0.3, z + 0.3
        vertices = (
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        )
        faces = (
            (0, 1, 2, 3), (5, 4, 7, 6), (4, 0, 3, 7),
            (1, 5, 6, 2), (4, 5, 1, 0), (3, 2, 6, 7),
        )
        glPushAttrib(GL_ENABLE_BIT)
        try:
            glDisable(GL_TEXTURE_2D)
            glDisable(GL_ALPHA_TEST)
            glBegin(GL_QUADS)
            for face in faces:
                for index in face:
                    glVertex3f(*vertices[index])
            glEnd()
        finally:
            glPopAttrib()

    # -- built-in third-person player model -------------------------------
    # F4 / third person should always show the player, even when no model pack
    # is installed for yes_steve_model.  This minimal blocky figure is a
    # fallback: it is drawn only when no mod consumed the ``render_player``
    # hook, so an installed model always takes precedence.
    BUILTIN_PLAYER_COLORS = {
        "head": (0.76, 0.60, 0.49),    # skin
        "body": (0.00, 0.62, 0.62),    # teal shirt
        "arm": (0.00, 0.55, 0.55),     # teal sleeve
        "leg": (0.24, 0.29, 0.55),     # blue trousers
    }

    def _builtin_white_texture(self):
        """A cached 1x1 white texture so solid-color parts render unmodified."""
        texture_id = getattr(self, "_builtin_white_tex", None)
        if texture_id is not None:
            return texture_id
        texture_id = GLuint()
        glGenTextures(1, texture_id)
        glBindTexture(GL_TEXTURE_2D, texture_id)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST)
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST)
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA,
                     GL_UNSIGNED_BYTE, (GLubyte * 4)(255, 255, 255, 255))
        self._builtin_white_tex = texture_id
        return texture_id

    def _draw_player_box(self, cx, cy, cz, hx, hy, hz, color):
        """One solid-color axis-aligned box in the current coordinate system."""
        r, g, b = color
        x0, x1 = cx - hx, cx + hx
        y0, y1 = cy - hy, cy + hy
        z0, z1 = cz - hz, cz + hz
        faces = (
            ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)),
            ((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)),
            ((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)),
            ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)),
            ((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)),
            ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)),
        )
        glColor3f(r, g, b)
        # glTexCoord2f(0, 0) leaves r=0 (no torchlight) and q=1 (full skylight),
        # so the lighting shader shades the solid color by day/night ambient.
        glTexCoord2f(0.0, 0.0)
        glBegin(GL_QUADS)
        for face in faces:
            for vertex in face:
                glVertex3f(*vertex)
        glEnd()

    def _draw_player_limb(self, joint_x, joint_y, angle, hx, hy, hz, color):
        """A limb hanging from a pivot, swung ``angle`` degrees about X."""
        glPushMatrix()
        glTranslatef(joint_x, joint_y, 0.0)
        glRotatef(angle, 1.0, 0.0, 0.0)
        self._draw_player_box(0.0, -hy, 0.0, hx, hy, hz, color)
        glPopMatrix()

    def draw_builtin_player(self):
        """Draw the fallback blocky player in third person (F4 / F5)."""
        player = self.player
        if player is None or player.is_spectator or player.playerDead:
            return
        colors = self.BUILTIN_PLAYER_COLORS
        x, y, z = player.position
        feet_y = y - player.FEET_OFFSET
        speed = math.hypot(getattr(player, "velocity_x", 0.0),
                           getattr(player, "velocity_z", 0.0))
        amount = min(1.0, speed / 4.0)
        swing = math.sin(getattr(player, "walk_phase", 0.0)) * 38.0 * amount
        glPushAttrib(GL_ENABLE_BIT | GL_COLOR_BUFFER_BIT | GL_CURRENT_BIT
                     | GL_TEXTURE_BIT | GL_DEPTH_BUFFER_BIT | GL_POLYGON_BIT)
        try:
            glDisable(GL_CULL_FACE)
            glDisable(GL_BLEND)
            glDisable(GL_ALPHA_TEST)
            glEnable(GL_TEXTURE_2D)
            glActiveTexture(GL_TEXTURE0)
            glBindTexture(GL_TEXTURE_2D, self._builtin_white_texture().value)
            glPushMatrix()
            glTranslatef(x, feet_y, z)
            glRotatef(-player.rotation[1], 0.0, 1.0, 0.0)
            # Legs (pivot at the hip), body, arms (pivot at the shoulder), head.
            self._draw_player_limb(-0.13, 0.70, swing, 0.11, 0.35, 0.11, colors["leg"])
            self._draw_player_limb(0.13, 0.70, -swing, 0.11, 0.35, 0.11, colors["leg"])
            self._draw_player_box(0.0, 1.025, 0.0, 0.25, 0.325, 0.13, colors["body"])
            self._draw_player_limb(-0.35, 1.35, -swing, 0.10, 0.325, 0.10, colors["arm"])
            self._draw_player_limb(0.35, 1.35, swing, 0.10, 0.325, 0.10, colors["arm"])
            self._draw_player_box(0.0, 1.575, 0.0, 0.225, 0.225, 0.225, colors["head"])
            glPopMatrix()
        finally:
            glPopAttrib()

    def render_third_person_player(self, dt=0.0):
        """Run the mod ``render_player`` hook, else draw the built-in model."""
        consumed = False
        if self.mod_loader is not None:
            results = self.mod_loader.post("render_player", scene=self, dt=dt)
            consumed = any(result is True for result in results)
        if not consumed:
            self.draw_builtin_player()

    def entity_types(self):
        """All spawnable entity types, keyed by entity id."""
        from game.entity.Cow import Cow
        from game.entity.Sheep import Sheep
        from game.entity.Sparrow import Sparrow
        from game.entity.Zombie import Zombie

        entities = {"cow": Cow, "sheep": Sheep, "sparrow": Sparrow, "zombie": Zombie}
        entities.update(self.mod_entity_types)
        return entities

    def _prove_entity_occluded(self, camera, bounds):
        """Cull only when one committed opaque voxel covers the whole AABB."""
        center = tuple((bounds[index] + bounds[index + 3]) / 2 for index in range(3))
        blocker, _ = self.cubes.first_committed_solid_on_segment(camera, center)
        if blocker is None:
            return None
        return blocker if Scene._blocker_covers_bounds(camera, bounds, blocker) else None

    @staticmethod
    def _blocker_covers_bounds(camera, bounds, blocker):
        inset = 0.02
        blocker_bounds = (
            blocker[0] - 0.5 + inset, blocker[1] - 0.5 + inset,
            blocker[2] - 0.5 + inset, blocker[0] + 0.5 - inset,
            blocker[1] + 0.5 - inset, blocker[2] + 0.5 - inset,
        )
        corners = tuple(
            (x, y, z)
            for x in (bounds[0], bounds[3])
            for y in (bounds[1], bounds[4])
            for z in (bounds[2], bounds[5])
        )
        if all(Scene._segment_crosses_aabb(camera, corner, blocker_bounds)
               for corner in corners):
            return True
        return False

    def _visible_entities(self):
        max_distance_squared = CHUNKS_RENDER_DISTANCE * CHUNKS_RENDER_DISTANCE
        candidates = []
        grid = getattr(self, "entity_grid", None)
        entities = (grid.query_radius(self.player.position, CHUNKS_RENDER_DISTANCE)
                    if grid is not None else self.entity)
        for entity in entities:
            if getattr(entity, "is_dead", False):
                continue
            dx = entity.position[0] - self.player.position[0]
            dy = entity.position[1] - self.player.position[1]
            dz = entity.position[2] - self.player.position[2]
            if dx * dx + dy * dy + dz * dz > max_distance_squared:
                continue
            bounds_getter = getattr(entity, "get_visibility_bounds", None)
            if bounds_getter is None:
                candidates.append((entity, None))
                continue
            bounds = tuple(bounds_getter())
            if self.cubes.frustum.cube_in_frustum(*bounds):
                candidates.append((entity, bounds))

        active = {id(entity) for entity, _ in candidates}
        self._entity_occlusion = {
            key: value for key, value in self._entity_occlusion.items() if key in active
        }
        if not candidates:
            self._occlusion_cursor = 0
            return []

        check_count = min(4, len(candidates))
        scheduled = {
            (self._occlusion_cursor + offset) % len(candidates)
            for offset in range(check_count)
        }
        self._occlusion_cursor = (self._occlusion_cursor + check_count) % len(candidates)
        camera = (
            self.player.position[0],
            self.player.position[1] - self.player.shift - self.player.cameraShake[0],
            self.player.position[2],
        )
        now = self.light.elapsed
        visible = []
        for index, (entity, bounds) in enumerate(candidates):
            if bounds is None or self._bounds_distance_squared(camera, bounds) < 64.0:
                self._entity_occlusion.pop(id(entity), None)
                visible.append(entity)
                continue

            key = id(entity)
            cached = self._entity_occlusion.get(key)
            if cached is not None and cached["state"] == "occluded":
                if self._committed_blocker(cached["blocker"]):
                    # A stationary camera/entity behind the same committed voxel
                    # needs no second eight-corner geometric proof every frame.
                    if cached.get("camera") == camera and cached.get("bounds") == bounds:
                        continue
                    if self._blocker_covers_bounds(camera, bounds, cached["blocker"]):
                        cached["camera"] = camera
                        cached["bounds"] = bounds
                        continue
                self._entity_occlusion.pop(key, None)
                cached = None

            if index not in scheduled:
                visible.append(entity)
                continue
            if (cached is not None and cached["state"] == "visible"
                    and now < cached["next_check"]):
                visible.append(entity)
                continue

            blocker = self._prove_entity_occluded(camera, bounds)
            if blocker is None:
                self._entity_occlusion[key] = {
                    "state": "visible", "next_check": now + 0.1,
                }
                visible.append(entity)
                continue
            confirmations = 1
            if (cached is not None and cached.get("state") == "pending"
                    and cached.get("blocker") == blocker):
                confirmations = cached["confirmations"] + 1
            if confirmations >= 2:
                self._entity_occlusion[key] = {
                    "state": "occluded", "blocker": blocker,
                    "camera": camera, "bounds": bounds,
                }
                continue
            self._entity_occlusion[key] = {
                "state": "pending", "blocker": blocker,
                "camera": camera, "bounds": bounds,
                "confirmations": confirmations,
            }
            visible.append(entity)
        return visible

    def _committed_blocker(self, position):
        cube = self.cubes.cubes.get(position)
        if cube is None or cube.type != "solid":
            return False
        chunk = self.cubes.render_chunks.get(self.cubes._get_chunk_key(position))
        return chunk is not None and not chunk.dirty

    @staticmethod
    def _bounds_distance_squared(point, bounds):
        dx = max(bounds[0] - point[0], 0.0, point[0] - bounds[3])
        dy = max(bounds[1] - point[1], 0.0, point[1] - bounds[4])
        dz = max(bounds[2] - point[2], 0.0, point[2] - bounds[5])
        return dx * dx + dy * dy + dz * dz

    @staticmethod
    def _segment_crosses_aabb(start, end, bounds, clearance=0.1):
        delta = tuple(end[index] - start[index] for index in range(3))
        length = math.sqrt(sum(value * value for value in delta))
        if length <= 1e-9:
            return False
        entry, leave = 0.0, 1.0
        for axis in range(3):
            low, high = bounds[axis], bounds[axis + 3]
            if abs(delta[axis]) <= 1e-12:
                if start[axis] < low or start[axis] > high:
                    return False
                continue
            first = (low - start[axis]) / delta[axis]
            second = (high - start[axis]) / delta[axis]
            if first > second:
                first, second = second, first
            entry = max(entry, first)
            leave = min(leave, second)
            if entry > leave:
                return False
        return leave >= 0.0 and entry * length < length - clearance

    def hitTestEntity(self, origin, direction, max_distance=3.0):
        """Return the closest visible entity under the crosshair."""
        length = math.sqrt(sum(component * component for component in direction))
        if length <= 1e-9:
            return None
        ray = tuple(component / length for component in direction)

        block, _ = self.cubes.hitTest(origin, ray, dist=math.ceil(max_distance))
        block_distance = max_distance
        if block is not None:
            offset = tuple(block[i] - origin[i] for i in range(3))
            block_distance = max(0.0, sum(offset[i] * ray[i] for i in range(3)) - 0.5)

        closest = None
        closest_distance = block_distance
        grid = getattr(self, "entity_grid", None)
        if grid is not None:
            endpoint = tuple(origin[index] + ray[index] * max_distance for index in range(3))
            entities = grid.query_segment(origin, endpoint, margin=0.1)
        else:
            entities = self.entity[:]
        for entity in entities:
            if getattr(entity, "is_dead", False):
                continue
            bounds = entity.get_hitbox()
            margin = getattr(entity, "pick_radius", 0.0)
            expanded = (
                bounds[0] - margin, bounds[1] - margin, bounds[2] - margin,
                bounds[3] + margin, bounds[4] + margin, bounds[5] + margin,
            )
            distance = self._rayAabbDistance(origin, ray, expanded)
            if distance is not None and distance <= closest_distance:
                closest = entity
                closest_distance = distance
        return closest

    @staticmethod
    def _rayAabbDistance(origin, direction, bounds):
        minimum = bounds[:3]
        maximum = bounds[3:]
        near, far = 0.0, float("inf")
        for axis in range(3):
            if abs(direction[axis]) < 1e-9:
                if origin[axis] < minimum[axis] or origin[axis] > maximum[axis]:
                    return None
                continue
            inverse = 1.0 / direction[axis]
            first = (minimum[axis] - origin[axis]) * inverse
            second = (maximum[axis] - origin[axis]) * inverse
            if first > second:
                first, second = second, first
            near = max(near, first)
            far = min(far, second)
            if near > far:
                return None
        return near

    def _register_entity(self, entity):
        self.entity.append(entity)
        self.entity_grid.add(entity)
        return entity

    def spawn_entity(self, factory, label, position=None):
        """Spawn an entity near the player, like Minecraft's spawn eggs."""
        import random

        if position is None:
            if self.player is None:
                print("No player to spawn near.")
                return None
            px, py, pz = self.player.position
            dx = random.randint(-4, 4)
            dz = random.randint(-4, 4)
            position = [px + dx, py + 2, pz + dz]

        entity = factory(self)
        entity.position = list(position)
        entity.rotation[1] = random.randint(0, 360)
        self._register_entity(entity)
        if self.mod_loader is not None:
            self.mod_loader.post("entity_spawned", scene=self, entity=entity,
                                 entity_id=label.lower())
        print(f"{label} spawned at {position}")
        return entity

    def spawn_entity_by_id(self, entity_id, position=None):
        """Spawn by entity id, used by spawn eggs."""
        factory = self.entity_types().get(entity_id)
        if factory is None:
            print(f"Unknown entity id: {entity_id}")
            return None
        return self.spawn_entity(factory, entity_id.capitalize(), position)

    def spawn_random_entity(self):
        """Spawn one random entity out of every loaded entity type."""
        import random

        types = self.entity_types()
        if not types:
            print("No entity types are loaded.")
            return None
        entity_id = random.choice(sorted(types))
        return self.spawn_entity_by_id(entity_id)

    def spawn_cow(self):
        from game.entity.Cow import Cow
        return self.spawn_entity(Cow, "Cow")

    def spawn_sheep(self):
        from game.entity.Sheep import Sheep
        return self.spawn_entity(Sheep, "Sheep")

    def spawn_zombie(self):
        """Spawn a zombie near the player (slightly above)."""
        import random
        from game.entity.Zombie import Zombie

        if self.player is None:
            print("No player to spawn near.")
            return

        px, py, pz = self.player.position
        dx = random.randint(-4, 4)
        dz = random.randint(-4, 4)
        spawn_pos = [px + dx, py + 2, pz + dz]

        zombie = Zombie(self)
        zombie.position = spawn_pos
        zombie.rotation[1] = random.randint(0, 360)
        self._register_entity(zombie)
        print(f"Zombie spawned at {spawn_pos}")
