"""Ad-hoc FPS benchmark harness (not part of the test suite)."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from tests.headless import create_host

import settings

PROFILE = os.environ.get("PROFILE") == "1"


def main():
    frames = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    scale = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    fullworld = os.environ.get("FULLWORLD") == "1"

    import json
    with open("gui/options.json", "r", encoding="utf-8") as fh:
        opts = json.load(fh)
    settings.SHADERS = bool(opts.get("shaders", True))
    settings.PLAYER_SHADOWS = bool(opts.get("player_shadows", False))
    settings.LEAVES_SWAY = bool(opts.get("leaves_sway", False))
    settings.SHADOW_QUALITY = str(opts.get("shadow_quality", "LOW")).upper()
    settings.CLOUD_QUALITY = str(opts.get("cloud_quality", "LOW")).upper()
    settings.SKY_QUALITY = str(opts.get("sky_quality", "HIGH")).upper()
    settings.BLACK_HOLE_ENABLED = bool(opts.get("black_hole_enabled", True))
    settings.WATER_VISUAL_STYLE = str(opts.get("water_visual_style", "REALISTIC")).upper()
    settings.WATER_QUALITY = str(opts.get("water_quality", "HIGH")).upper()
    settings.VISUAL_STYLE = str(opts.get("visual_style", "original")).lower()

    import tests.world_harness as wh
    from rendering.visual_styles import VisualStyleManager

    host = create_host(int(854 * scale), int(480 * scale))
    scene = wh.create_world(host, seed=1337, chunks=9)
    if fullworld:
        t0 = time.perf_counter()
        scene.worldGen._gen_fast_sequential(int(os.environ.get("GEN_CHUNKS", "6000")))
        print(f"generated {scene.worldGen.generated_count} chunks in "
              f"{time.perf_counter()-t0:.1f}s")
        for _ in range(200):
            dirty = [c for c in scene.cubes.render_chunks.values() if c.dirty]
            if not dirty:
                break
            scene.cubes.rebuild_dirty_chunks(
                scene.player.position, max_rebuilds=1000,
                cube_budget=100000, time_budget=0,
            )
        if scene.light.voxel_lighting is not None:
            scene.light.voxel_lighting.flush(timeout=30.0)

    style_manager = VisualStyleManager(scene, host)
    scene.visual_style_manager = style_manager
    host.before_flip = style_manager.before_flip
    if style_manager.get_active() == "anime_illustration":
        style_manager.initialize_anime()

    scene.genTime = 10 ** 9

    def frame(dt):
        scene.updateScene(dt)
        if not style_manager.draw_hud():
            scene.player.inventory.draw()
            scene.gui.update()

    for _ in range(15):
        frame(1 / 60.0)
        host.flip()

    from OpenGL.GL import glFinish
    samples = []
    stages = {"update": 0.0, "hud": 0.0, "pre": 0.0, "flip": 0.0}
    profiler = None
    if PROFILE:
        import cProfile
        profiler = cProfile.Profile()
        profiler.enable()
    for i in range(frames):
        glFinish()
        t0 = time.perf_counter()
        t = time.perf_counter()
        scene.updateScene(1 / 60.0)
        t1 = time.perf_counter(); stages["update"] += t1 - t
        t = time.perf_counter()
        if not style_manager.draw_hud():
            scene.player.inventory.draw()
            scene.gui.update()
        t2 = time.perf_counter(); stages["hud"] += t2 - t
        # host.flip() owns the before_flip callback; calling it here as well
        # would render the UI twice and understate the game's real FPS.
        t3 = time.perf_counter()
        host.flip()
        t4 = time.perf_counter(); stages["flip"] += t4 - t
        glFinish()
        samples.append(time.perf_counter() - t0)
    if profiler is not None:
        profiler.disable()

    samples = samples[frames // 4:]
    samples.sort()
    avg = sum(samples) / len(samples)
    vis = scene.cubes.select_visible_chunks(scene.player.position)
    tris = 0
    for c in vis:
        for b in ("batch", "cutout_batch", "overlay_batch"):
            bts = getattr(c, b)
            if bts is not None:
                for e in bts._entries:
                    tris += e[2].count
    print(f"visible_chunks={len(vis)} total_render_chunks={len(scene.cubes.render_chunks)} "
          f"verts={tris} style={scene.visual_style_manager.get_active()} "
          f"sky={settings.SKY_QUALITY} water={settings.WATER_QUALITY}")
    n = len(samples)
    print(f"frames={n} avg={avg*1000:.2f}ms ({1/avg:.1f} fps) "
          f"p50={samples[n//2]*1000:.2f}ms ({1/samples[n//2]:.1f} fps) "
          f"p95={samples[int(n*0.95)]*1000:.2f}ms max={samples[-1]*1000:.2f}ms")
    tot = sum(stages.values())
    print("stages ms/frame: " + " ".join(
        f"{k}={v/frames*1000:.2f}" for k, v in stages.items()) +
        f"  sum={tot/frames*1000:.2f}")
    if profiler is not None:
        import io
        import pstats
        stream = io.StringIO()
        pstats.Stats(profiler, stream=stream).sort_stats("tottime").print_stats(45)
        print(stream.getvalue()[:16000])
    host.close()


if __name__ == "__main__":
    main()