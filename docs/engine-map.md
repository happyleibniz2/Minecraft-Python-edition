# Engine map — Phase 1 inspection

Inspection date: 2026-12-01. This document describes the code that is actually
executed, not the architecture suggested by asset filenames. No rendering code
was changed during this inspection.

## Stack summary

The project is a Python 3.12 / pyglet 2.1.19 first-person voxel game with one
manually owned `pyglet.window.Window`, a manual main loop (not `pyglet.app.run`),
and NumPy-based terrain generation/culling. The live world renderer is an
OpenGL **compatibility-profile** renderer: VBO-backed fixed-function vertex
arrays, `GL_QUADS`, matrix-stack operations, and an inline GLSL 1.20 world
lighting shader. A separate inline GLSL 330 cloud pass uses a VAO/VBO and a
full-screen triangle. The HUD is a native pyglet 2.x `Batch` of sprites, shapes,
and labels. The game currently calls both `pyglet.gl` and PyOpenGL; the new
harness added in Phase 1 uses pyglet's GL API only. There is no scene-color FBO
or active deferred post-processing pipeline. The only active FBO is the sun /
moon depth-only shadow map.

## Verified window and GL context

### Entry point and window creation

- `minecraft_main_program.py:create_host()` constructs
  `game.host.PygletHost`; `PygletHost._create_window()` first requests
  `pyglet.gl.Config(double_buffer=True, depth_size=24, sample_buffers=1,
  samples=4)`, then falls back to `Config(double_buffer=True, depth_size=24)`.
- Neither config specifies `major_version` or `minor_version`. The window is
  created directly with `pyglet.window.Window(..., visible=not headless)`.
- `minecraft_main_program.py` and every other pyglet importer set
  `pyglet.options['shadow_window'] = False` before importing pyglet GL modules.
  The game owns one window/context. `MINECRAFT_HEADLESS=1` makes that window
  invisible; tests use the same `PygletHost(headless=True)` path.

### Actual runtime result (not assumed)

Command: a standalone invisible-context probe using the real `PygletHost`, then
an additional hidden window requesting `Config(major_version=3,
minor_version=3, double_buffer=True, depth_size=24)`.

```text
GAME PygletHost
  visible: False
  config major/minor: None None
  config double_buffer/depth: True 24
  actual GL_VERSION: 4.6.0 - Build 27.20.100.8190
  GL_RENDERER: Intel(R) UHD Graphics 630
  profile mask: 2 (1=core, 2=compatibility)
NEW 3.3 TEST WINDOW
  visible: False
  config major/minor: 3 3
  config double_buffer/depth: True 24
  actual GL_VERSION: 4.6.0 - Build 27.20.100.8190
  GL_RENDERER: Intel(R) UHD Graphics 630
  profile mask: 2 (1=core, 2=compatibility)
```

Thus the game requests no specific GL version and receives compatibility GL
4.6 on this machine. Even the test window requesting 3.3 receives a
compatibility-profile 4.6 context through this pyglet/WGL path. A 3.3 **core**
profile must not be assumed here or in later shaders/tests.

## Relevant file tree

```text
minecraft_main_program.py       startup, menu functions, manual main loop, input
settings.py                     persisted options, defaults, font registration
functions.py                    block texture loader, geometry, legacy text helper
game/
  host.py                       sole pyglet Window and normalized input events
  frame_clock.py                variable-step frame limiter / FPS counter
  Scene.py                      scene update and world/HUD-overlay render order
  graphics.py                   VBO-backed fixed-function world vertex lists
  shader_utils.py               strict compile/link + post-link GL-error checks
  blocks/
    Cube.py                     CPU block record: name, position, textures, type
    CubeHandler.py              block storage, fluid state, culling, draw order
    RenderChunk.py              16x8x16 mesh builders and render batches
    Water.py                    animated water groups and CPU wave geometry
  Lighting/Light.py             active GLSL 120 world shader + shadow FBO
  world/
    worldGenerator.py           generation queue and block-dict/save bridge
    gen_worker.py               uint8 chunk volumes and transient block palette
    DayNightCycle.py            sky/fog colors and celestial light direction
    Clouds.py                   GLSL 330 volume clouds + billboard fallback
  GUI/
    GUI.py                      HUD/menu texture registry and tooltip state
    renderer.py                 pyglet Batch/Sprite/shapes/Label renderer
    styles.py                   existing original/dark/contrast widget themes
    ModalWindow.py              modal inventory surface and click handling
  entity/Inventory.py           hotbar, health, stack counts, inventory window
  TouchControls.py              optional touch HUD drawn through GUI renderer
shaders/                        standalone GLSL 330 deferred pack; not loaded by game
tests/
  headless.py                   shared invisible host, PNG capture, logging, timing
  conftest.py                   pytest session logging + Phase 1 fixtures
  test_utils.py                 Phase 1 reusable harness helpers
  test_smoke.py                 Phase 1 hidden-window smoke/performance tests
  run_all.py                    standalone unittest discovery runner
```

## Ten most important files

1. **`minecraft_main_program.py`** — creates the host, scene, GUI and player;
  owns the manual frame loop, menus, settings callbacks, and final buffer flip.
2. **`game/host.py`** — `PygletHost` owns the only real game Window, pumps OS
  events, normalizes keyboard/mouse state, calls `before_flip`, and swaps.
3. **`game/Scene.py`** — `Scene.updateScene()` and `Scene.draw()` define the
  actual world render order; also owns sky, clouds, shadows and overlays.
4. **`game/blocks/CubeHandler.py`** — maps world positions to `Cube` objects,
  owns 16x8x16 render chunks, culls/sorts them, and draws opaque/cutout/water.
5. **`game/blocks/RenderChunk.py`** — performs incremental meshing and groups
  quads by texture and vertex formats before uploading VBO-backed batches.
6. **`game/graphics.py`** — `FixedFunctionVertexList` and `DisposableBatch`
  implement the world's VBO-backed compatibility draw path.
7. **`functions.py`** — `load_textures()` recursively loads individual block
  textures and builds the per-block six-face texture table; there is no atlas.
8. **`game/Lighting/Light.py`** — contains the active GLSL 120 terrain shader,
  torch/skylight uniforms, fog, PCF shadow sampling and shadow-map FBO.
9. **`game/GUI/renderer.py`** — `UIRenderer` queues and draws all native pyglet
  UI images, shapes and text, restoring `window.projection` / `window.view`.
10. **`settings.py`** — loads/saves `gui/options.json`, validates quality and
  shader options, and holds the module-level runtime settings.

## 1–16 subsystem findings

### 1. Entry point / window / requested GL version

Covered above. The important integration point is
`game.host.PygletHost._create_window()`, not a `pyglet.app.run()` application.
The actual game context is compatibility profile.

### 2. GLSL versions actually in use

- Active world shader: inline `VERTEX_SHADER` / `FRAGMENT_SHADER` in
  `game/Lighting/Light.py`, both **`#version 120`**.
- Active volumetric cloud shader: inline `CLOUD_VERTEX_SHADER` /
  `CLOUD_FRAGMENT_SHADER` in `game/world/Clouds.py`, both
  **`#version 330 core`**.
- Disk files under `shaders/` use **`#version 330 core`** except
  `pipeline_config.glsl`, which has no `#version` and is a declaration include.
  No Python file references these shader paths; they are not the active world
  pipeline.
- HUD shaders are pyglet 2.x's own sprite/shape/text programs, not project
  shader files.

### 3. Render loop and callback order

There is no game `on_draw` or `schedule_interval` callback. The bottom of
`minecraft_main_program.py` runs `while not host.closed`:

1. Compute/clamp `dt`; `handler.begin_frame(dt)`; `host.pump()`.
2. If in a menu, call the current `mainFunction`; menu functions draw and flip.
3. During gameplay: `scene.updateScene(dt)` → `player.inventory.draw()` →
   `gui.update()` → optional touch overlay/info text → `host.flip()` →
   `clock.tick(MAX_FPS)`.
4. `Scene.updateScene()` generates/updates the world, sets fog/projection,
   clears, updates the player/entities, then calls `Scene.draw()`.
5. `Scene.draw()` order: camera → atmosphere dome → celestial sky → clouds →
   shadow map → `light.begin_render()` → opaque/cutout chunks/entities/water /
   particles/mod hook → `light.end_render()` → 2D held item/water/damage
   overlays.
6. `host.flip()` first calls `host.before_flip`, which is
   `gui.renderer.render`, then calls `Window.flip()`. Thus native pyglet UI is
   drawn after the world and immediately before the swap.
7. Paused gameplay uses `scene.drawPaused()` → inventory/GUI queues → the pause
   menu function, which flips.

`PygletHost.pump()` calls `Window.dispatch_events()`,
`platform_event_loop.dispatch_posted_events()`, and `pyglet.clock.tick()`.

### 4. Chunk/block data and material IDs

- Persistent/save-facing world data: `worldGenerator.blocks` is
  `{world_position: block_name}` and is pickled by `saveWorld()` in the entry
  point. Saves therefore use names, not numeric material IDs.
- Live block data: `CubeHandler.cubes` maps positions to `Cube` records.
  `Cube.__slots__ = ('name', 'p', 't', 'type')`; `name` is a string, `t` is the
  six-face texture table, and `type` is `solid`, `alpha`, or `blend`.
- Render sections: `CubeHandler.RENDER_CHUNK_SIZE = (16, 8, 16)`;
  `RenderChunk.cubes` duplicates the position-to-Cube mapping for meshing.
- Generated column chunks are different from render sections: worker output is
  a `uint8` `(height, 4, 4)` volume indexed through `gen_worker.BLOCK_NAMES`.
  `CubeHandler.add_generated_chunk()` converts IDs back to block names. The
  palette is not a vertex/material attribute and is not the save format.

### 5. Meshing and exact vertex attributes

`RenderChunk.rebuild_step()` visits visible faces and `_queue_quad()` groups
same-state quads. `_flush_builders()` emits:

- `v3f/static`: world-space XYZ positions, four vertices per face;
- `t3f/static` when lighting exists: `(u, v, torch_light)`; `t2f/static` for
  water or when no light object exists;
- `c3f/static` or `c4f/static`: per-vertex tint plus CPU face shading
  (top 1.0, bottom 0.5, N/S 0.8, E/W 0.6);
- optional `<location>g1f`: one generic float wind/sway weight for leaves and
  tall grass.

Draw mode is **`GL_QUADS`**. `game/graphics.py` uploads these arrays to VBOs but
binds fixed-function position/color/texture pointers plus a generic sway
attribute. World meshes do **not** use VAOs.

**No normal attribute, block-ID attribute, or material-ID attribute is emitted.**
The CPU-side `Cube.name` is not available to GLSL. A face normal could only be
reconstructed by adding mesh data or deriving it from positions/geometry; the
current fragment inputs do not contain it.

### 6. Block textures / atlas / binding

`functions.load_textures(scene)` recursively scans `textures/`, loads each PNG
with `pyglet.image.load`, creates a texture (mipmapped for 8/16/32/64px images),
and wraps each in a separate `pyglet.graphics.TextureGroup`. `scene.block[name]`
is a six-texture face tuple. `DisposableBatch.draw()` calls each group's
`set_state()` before drawing and `unset_state()` afterward. UVs are the full
`(0,0)..(1,1)` range per face.

**There is no combined texture atlas and no atlas loader.** Reusing “the atlas”
in a later phase must therefore mean these existing individual textures/groups.
Water strips are split into frame textures with `get_region`; that is animation,
not a block atlas.

### 7. Shader construction / caching / binding

`game.shader_utils.compile_shader_program()` uses PyOpenGL
`compileShader`/`compileProgram`, checks compile and link status, then raises on
any GL error after link. `Light.initialize()` compiles once per `Light` object,
stores the numeric program and all uniform locations, and is called by
`Scene.initScene()`. `Light.begin_render()` sets `glUseProgram` and uniforms;
`Light.end_render()` restores program 0 and texture unit 0.

`Clouds._initialize_volume_shader()` similarly compiles once per `Clouds`
object, caches uniform locations, and creates one VAO/VBO full-screen triangle.
`Scene.resetScene()` closes and recreates `Light` and `Clouds`, so any future
manager must account for resource replacement on world reset.

### 8. Existing shader files

Active inline shaders are described in sections 2, 9, 11 and 12. The following
disk files form an **unreferenced** GLSL 330 deferred pack (no Python loader or
pipeline references them):

- `shaders/pipeline_config.glsl` — shared uniform declarations/macros for the
  proposed pack; not a standalone shader.
- `shaders/shadow/shadow.vsh` — transforms terrain into a shadow projection.
- `shaders/shadow/shadow.fsh` — writes a scalar shadow-depth output.
- `shaders/gbuffers/gbuffers_terrain.vsh` — terrain G-buffer varyings, sway and
  shadow coordinates.
- `shaders/gbuffers/gbuffers_terrain.fsh` — writes albedo/specular/normal/depth
  and other proposed MRT attachments.
- `shaders/gbuffers/gbuffers_cloud.vsh` — transforms proposed cloud geometry.
- `shaders/gbuffers/gbuffers_cloud.fsh` — procedural cloud density into
  `colortex13`.
- `shaders/deferred/deferred.vsh` — full-screen deferred vertex pass.
- `shaders/deferred/deferred.fsh` — proposed sun/ambient/shadow/volumetric
  deferred lighting.
- `shaders/translucent/water.vsh` — proposed water geometry varyings.
- `shaders/translucent/water.fsh` — proposed SSR/refraction/foam water pass.
- `shaders/composite/composite.fsh` — proposed bloom accumulation, color
  grading, depth of field and motion blur composite.
- `shaders/final/final.vsh` — full-screen final vertex pass.
- `shaders/final/final.fsh` — proposed TAA/FXAA/tone-map/film-grain output.

These files must not be mistaken for working scene post-processing. Only the
shadow FBO in `Light.py` exists in the active Python renderer.

### 9. Lighting

`DayNightCycle._recalculate()` computes sky brightness, fog/zenith/horizon
colors and a normalized celestial `light_direction`. The active world fragment
shader mixes day/night sky illumination, takes the maximum of sky and flickering
warm torch light, applies PCF sun/moon shadows and procedural cloud shadowing,
then applies color adjustments and fog. Torch intensity arrives per vertex in
texture-coordinate Z. There is no normal-driven N·L lighting in the active world
shader; CPU face colors provide directional shade.

`Light._initialize_shadow_map()` creates a depth-only `GL_DEPTH_COMPONENT24`
texture/FBO at 512/1024/2048 according to `SHADOW_QUALITY`. The shadow pass uses
fixed-function matrices and program 0.

### 10. Sky

- `Scene.drawAtmosphereSky()` draws a cached VBO dome with per-vertex colors
  interpolated between `DayNightCycle.horizon_color` and `zenith_color`.
- `Scene.drawCelestialSky()` draws VBO star/galaxy points and textured sun/moon
  quads. Textures are prepared by `configure_celestial_textures()`.
- The main-menu background is separate: `Scene.drawPanorama()` draws six
  panorama textures on an immediate-mode cube.

### 11. Clouds

`Clouds.render()` selects `_render_volume()` when its GLSL 330 program compiled
and lighting is enabled. That pass ray-marches a height-bounded cloud volume
using a VAO/VBO full-screen triangle; quality levels are LOW/MEDIUM/HIGH/ULTRA /
INSANE. Compilation/runtime failure or disabled shaders selects `_render_puffs()`,
which draws sorted textured billboards with immediate-mode quads. Wind offsets
also feed the world shader's cloud shadows.

### 12. Water

`game/blocks/Water.py` loads still/flow vertical frame strips into
`AnimatedTextureGroup`s and computes CPU wave-displaced face vertices.
`RenderChunk` places water in `water_batch`; `CubeHandler.render_water()` draws
visible chunks back-to-front with alpha blending and depth writes disabled.
Water uses the same active `Light` world shader as terrain. The separate
`shaders/translucent/water.*` files are unused. Underwater fog and a textured
screen overlay are handled in `Scene.updateScene()` / `drawWaterOverlay()`.

### 13. Fog / atmosphere

`Scene.initScene()` enables linear fixed-function fog. `Scene.updateScene()` sets
its color/start/end from `DayNightCycle` (10–64 above water) or biome water fog
(0–24 underwater), and mirrors those values into `Light.set_environment()`.
The active GLSL 120 fragment shader performs its own fog mix using view-space
distance. The sky dome/celestial passes explicitly disable fog.

### 14. HUD and text

`game/GUI/GUI.py` loads textures and owns tooltip/crosshair registration.
`game/GUI/renderer.py::UIRenderer` queues `Sprite`, `shapes.Rectangle/Circle/Arc`,
and `pyglet.text.Label` objects into layered pyglet `Batch` groups. `render()`
temporarily installs an orthographic `window.projection`, draws the batch, then
restores matrices and clears the queue. `functions.drawInfoLabel()` is a legacy
positioning wrapper over the same native renderer. No text is baked into new HUD
artwork by this architecture.

- Health/hotbar/stack counts: `game/entity/Inventory.py::Inventory.draw()` and
  `updateWindow()` use heart/hotbar/item textures and native labels.
- Selected item frame: `sel_inventory` texture; crosshair: `GUI.shows` updated
  by the main loop.
- Modal inventory: `ModalWindow.drawWindow()` plus `Inventory.updateWindow()`.
- Damage feedback: `Scene.drawDamageOverlay()` draws a translucent red quad.
- Notifications: `GUI.showText()` / `GUI.update()` render a fading native-label
  tooltip.
- Touch controls: `TouchControls` uses renderer circles/rings and native text.
- Existing widget theme selector: `game/GUI/styles.py` defines `original`,
  `dark`, `contrast`; `GUI.set_style()` / `cycle_style()` changes widget colors.
  This is not a world visual-style selector.

### 15. Settings

`settings.load_options()` reads `gui/options.json`, returning `{}` for missing,
invalid or unreadable files. `save_options()` explicitly serializes current
keys. Runtime values are module constants initialized from the loaded dict with
fallbacks and validation: shaders, player shadows, leaves sway, shadow/cloud
quality, anti-aliasing, dynamic lighting, difficulty, and sound volume. Setter
functions update a value and immediately save. There is currently no
`visual_style` key.

### 16. Existing style / quality selectors

- GUI color theme: `game/GUI/styles.py` + `GUI.set_style()` / `cycle_style()`.
- World shader on/off: `settings.SHADERS`, `Light.set_enabled()` and the shader
  settings menu in `minecraft_main_program.py`.
- Shadow quality: LOW/MEDIUM/HIGH; cloud quality: LOW/MEDIUM/HIGH/ULTRA/INSANE.
- Other toggles: anti-aliasing, dynamic lighting, player shadows and leaves sway.

No existing original/anime world-renderer dispatch exists.

## Visual-style dispatch integration point

A future manager has two distinct seams; there is **not** one existing central
shader/texture getter that can honestly cover the whole renderer:

1. **World pass:** `Scene.draw()` is the top-level ordering boundary around
   `Light.begin_render()`, `CubeHandler.render()/render_water()` and
   `Light.end_render()`. The actual current program getter/binder is
   `Light.begin_render()`; actual texture lookup/binding is distributed through
   `CubeHandler.get_face_texture()`, `RenderChunk` and `DisposableBatch.draw()`.
   A manager can own the active style and delegate the original path to these
   existing objects, but replacing only one call in the main loop would not put
   it on every shader/texture lookup path.
2. **Frame/output and HUD:** `PygletHost.flip()` / `host.before_flip` is the
   boundary between the world and native UI. `GUI.renderer` is the HUD
   presentation boundary. A world-only off-screen pass would need to end before
   `before_flip` so HUD rendering is not unintentionally post-processed.
3. **Lifecycle/settings:** the manager would be constructed alongside `Scene` in
   `minecraft_main_program.py`, but `Scene.resetScene()` recreates Light/Clouds;
   original resources must be re-resolved after reset. Persisted selection
   belongs in `settings.py` with the same validation/fallback pattern as the
   existing options.

These are inspection findings only; no dispatch was implemented in Phase 1.

## Risks when adding a second shader path

1. **Profile mismatch:** the game is compatibility GL 4.6, not guaranteed 3.3
   core. The world relies on fixed-function arrays/matrices, `GL_QUADS`, fog,
   alpha test and GLSL 120 builtins that a true core profile rejects.
2. **Missing mesh semantics:** no normals or material IDs reach GLSL. The only
   material identity is CPU-side `Cube.name`; face shade is just a color.
3. **Geometry incompatibility:** world VBOs are not VAO-backed and use quads.
   A core-only path needs VAOs and triangles/indices, which is a separate
   meshing concern rather than a shader-only edit.
4. **No atlas:** each face group binds an individual texture. Designing a second
   path around atlas rectangles or a material texture unit would not match the
   current data.
5. **Shared mutable GL state:** Light binds program 0 on exit, shadow map uses
   texture unit 1, world textures use unit 0, and clouds/matrix code pushes
   compatibility attributes. A second path must restore program, texture units,
   framebuffer, viewport, depth/blend state and matrices exactly.
6. **Resource lifetime:** `Scene.resetScene()` deletes/recreates shader and
   shadow resources. Cached raw program/texture IDs can become stale.
7. **Post-process boundary:** rendering directly to the default framebuffer is
   the current original path. An off-screen anime path must not change original
   allocation or accidentally include the HUD drawn by `before_flip`.
8. **Unused shader pack:** `shaders/` suggests a deferred pipeline that is not
   connected. Building on it as though it were active would introduce MRT/FBO
   and uniform assumptions that the game does not satisfy.
9. **Mixed modern/legacy passes:** the GLSL 330 cloud pass coexists with GLSL
   120 terrain. A new style switch must not disable one globally or leak VAO /
   fixed-function state into the other.
10. **Headless context lifetime:** existing GL tests share one invisible host to
    avoid stale pyglet texture/GL IDs. Additional fixture windows must restore
    the previous context before the shared world tests resume.

## Unknowns / decisions deferred beyond Phase 1

- Whether target platforms can provide a true 3.3 core context through the
  current pyglet/WGL path; this machine returns compatibility profile even when
  3.3 is requested.
- How stone/organic/metal/crystal categories should map every built-in and mod
  block name. No numeric material taxonomy currently exists, and metal/crystal
  are not represented as a general block property.
- Whether the unreferenced `shaders/` deferred pack is intended for future use;
  it is not currently integrated and is not a valid description of the runtime.
- The exact future material-ID/normal mesh extension design. Phase 3 explicitly
  forbids adding those attributes, so its material-ID input cannot be claimed
  from the current mesh.
- The game has health and inventory/status displays, but no separate hunger
  data source was identified in the inspected HUD path. Restyling a hunger
  indicator must not invent gameplay data.

## Phase 1 harness integration points

Only test infrastructure and this document are touched. New pytest fixtures are
added to `tests/conftest.py`; reusable helpers live in `tests/test_utils.py`;
`tests/test_smoke.py` uses the same helpers through `unittest` so both
`python3 -m pytest tests/ -v` and the existing `tests/run_all.py` discover the
same smoke tests. On Windows, “headless” means an invisible WGL window because
the available ANGLE/EGL path is ES-only; no visible window or audio is allowed.
