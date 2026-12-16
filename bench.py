"""FPS benchmarks: use --live for the visible launcher with terrain streaming."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

PROFILE = os.environ.get("PROFILE") == "1"


def main():
    from tests.headless import create_host
    import settings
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


def live_gameplay():
    """Measure actual pump-to-pump wall time, including loading work during play."""
    import argparse
    import math
    import runpy
    import shutil
    import tempfile
    from unittest.mock import patch

    parser = argparse.ArgumentParser(description=live_gameplay.__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--world', default=os.path.join('saves', 'Current_world'))
    parser.add_argument('--seconds', type=float, default=10, help='seconds of simulated movement')
    parser.add_argument('--style', choices=('original', 'anime_illustration'))
    args = parser.parse_args()
    if not os.path.isfile(os.path.join(args.world, 'world.dat')):
        parser.error('expected a saved world containing world.dat')
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error('--seconds must be positive and finite')

    import numpy as np
    import pyglet
    pyglet.options['debug_gl'] = False
    pyglet.options['shadow_window'] = False
    from pyglet.window import key
    from game.host import PygletHost
    import settings

    pump = PygletHost.pump
    started = False
    last_frame = None
    elapsed_simulation = 0.0
    initial_chunks = initial_blocks = 0
    samples = []

    def drive(host):
        nonlocal started, last_frame, elapsed_simulation, initial_chunks, initial_blocks
        pump(host)
        game = sys.modules['minecraft_main_program']
        if not started:
            game.start_new_game(game.world_library.entry(copy_path))
            started = True
        if host.closed or game.IN_MENU or game.PAUSE:
            if last_frame is not None:
                host.closed = True
            return
        scene = game.scene
        now = time.perf_counter()
        if last_frame is None:
            initial_chunks = scene.worldGen.generated_count
            initial_blocks = len(scene.cubes.cubes)
            print(f'Live gameplay: {settings.VISUAL_STYLE}, {host.size}, {initial_blocks} blocks', flush=True)
            scene.player.rotation[0] = -5  # look across the terrain, even if saved facing down
        else:
            samples.append(now - last_frame)
            elapsed_simulation += game.dt
        last_frame = now
        if elapsed_simulation >= args.seconds:
            ms = np.array(samples) * 1000
            print(f'Live result: {len(ms)} frames, {1000/ms.mean():.1f} FPS, '
                  f'p50={np.median(ms):.2f}ms p95={np.percentile(ms, 95):.2f}ms '
                  f'max={ms.max():.2f}ms; streamed {scene.worldGen.generated_count-initial_chunks} '
                  f'chunks, {len(scene.cubes.cubes)-initial_blocks} blocks', flush=True)
            host.closed = True
            return
        host.keys_down.update((key.W, key.LCTRL))
        scene.player.queue_look(40 * game.dt, 0)

    with tempfile.TemporaryDirectory(prefix='minecraft-benchmark-') as directory:
        copy_path = shutil.copytree(args.world, os.path.join(directory, 'world'))
        with patch.object(PygletHost, 'pump', drive), \
             patch.object(settings, 'OPTIONS_FILE', os.path.join(directory, 'options.json')), \
             patch.object(settings, 'VISUAL_STYLE', args.style or settings.VISUAL_STYLE), \
             patch.dict(os.environ, {'MINECRAFT_HEADLESS': '0'}):
            runpy.run_path(os.path.join(ROOT, 'start.py'), run_name='__main__')


def chunk_generation():
    """Time complete terrain volumes on one worker, without graphics or audio."""
    import argparse
    import math
    import random
    import statistics
    from game.world import gen_worker

    parser = argparse.ArgumentParser(description=chunk_generation.__doc__)
    parser.add_argument('--chunks', action='store_true')
    parser.add_argument('--backend', choices=('auto', 'numpy', 'numba'), default='auto')
    parser.add_argument('--samples', type=int, default=96, help='unique origins per seed')
    parser.add_argument('--seeds', type=int, nargs='+', default=(7331, 1337, 202))
    parser.add_argument('--check-ms', type=float, help='fail if measured overall mean exceeds this target')
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('--samples must be positive')
    samples = []
    for seed in args.seeds:
        start = time.perf_counter()
        rng = random.Random(seed ^ 0x5DEECE66D)
        offsets = tuple(rng.uniform(-8192, 8192) for _ in range(16))
        gen_worker.configure(seed, offsets, (4,384,4), -64, 319, 63, backend=args.backend)
        gen_worker.generate_chunk((4096,-4096))  # includes first worker/JIT initialization
        setup = time.perf_counter() - start
        series = []
        for i in range(args.samples):
            origin = (4*(i - args.samples//2), 4*((i*17) % 47 - 23))
            start = time.perf_counter_ns()
            gen_worker.generate_chunk(origin)
            series.append((time.perf_counter_ns()-start)/1e6)
        samples.extend(series)
        print(f'seed={seed}: setup+first chunk={setup:.3f}s; mean={statistics.mean(series):.3f} ms')
    samples.sort()
    mean = statistics.mean(samples)
    print(f'{gen_worker.backend_name()}, {len(samples)} fresh 4x384x4 chunks, ms per chunk: '
          f'mean={mean:.3f} p50={statistics.median(samples):.3f} '
          f'p95={samples[math.ceil(0.95*len(samples))-1]:.3f} max={samples[-1]:.3f}')
    if args.check_ms is not None and mean > args.check_ms:
        raise SystemExit(1)


if __name__ == "__main__":
    if '--chunks' in sys.argv:
        chunk_generation()
    elif '--live' in sys.argv:
        live_gameplay()
    else:
        main()
