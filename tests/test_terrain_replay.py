"""CPU gameplay replay. Uses real physics, a spawned terrain worker and live
cube/lighting/save handlers, without constructing a host, scene renderer or GUI.
Run with ``python -m unittest tests.test_terrain_replay`` or strict_headless.py.
"""

import hashlib
import math
import multiprocessing
import random
import statistics
import tempfile
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pyglet
pyglet.options['shadow_window'] = False
from tests.strict_mode import STRICT, assert_headless, configure_pyglet
configure_pyglet(pyglet)

import settings
from game.Lighting.Light import Light
from game.Mod.forge.mod_loader import ModLoader
from game.blocks.CubeHandler import CubeHandler
from game.blocks.DestroyBlock import DestroyBlock
from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.world import gen_worker
from game.world.SaveManager import save_world, read_world, restore_world
from game.world.worldGenerator import worldGenerator
from mods.envelope import mod as envelope


class GenerationParityTests(unittest.TestCase):
    def test_accelerated_decoration_matches_python_rng_and_handles_exhaustion(self):
        kernel = gen_worker._compiled_kernel()
        if kernel is None:
            self.skipTest('Numba unavailable')
        seeds = [0, 1, (1 << 32)-1, 1 << 32, (1 << 64)-1]
        seeds += random.Random(412).sample(range(1 << 50), 96)
        for seed, words in zip(seeds, kernel.decoration_words(np.asarray(seeds, np.uint64))):
            rng = random.Random(seed)
            self.assertEqual(words.tolist(), [rng.getrandbits(32) for _ in words])
        generator = worldGenerator(None, seed=-7331)
        args = (-7331, generator._noise_offsets, settings.CHUNK_SIZE,
                generator.MIN_Y, generator.MAX_Y, generator.SEA_LEVEL)
        gen_worker.configure(*args, backend='numpy')
        expected = gen_worker.generate_chunk((-4, -12))[1]
        gen_worker.configure(*args, backend='numba')
        with patch.object(kernel, 'decoration_words', lambda seeds: np.empty((len(seeds), 0), np.uint32)):
            np.testing.assert_array_equal(gen_worker.generate_chunk((-4, -12))[1], expected)

    def test_seeded_volumes_match_pre_optimization_bytes(self):
        # Captured before changing the worker. Includes tree crowns rooted in
        # adjacent chunks, negative positions, oceans, caves, ores and bedrock.
        golden = {7331: '4a87d3da772e8a3cf8cc3757fef671a19427a41a877dbb1f4c8debbd015d72f1',
                  1337: '7084add9736f73b05186567e1bf25f8128a39749bb9b46d482f89c955216858e',
                  202: '8a6e76df58893010dac30bc61976843d0c0add394b0460f9bd9c69353b9e7901'}
        for seed, expected in golden.items():
            rng = random.Random(seed ^ 0x5DEECE66D)
            args = seed, tuple(rng.uniform(-8192, 8192) for _ in range(16)), (4,384,4), -64, 319, 63
            gen_worker.configure(*args, backend='auto')
            for backend in {gen_worker.backend_name(), 'numpy'}:
                with self.subTest(seed=seed, backend=backend):
                    gen_worker.configure(*args, backend=backend)
                    digest = hashlib.sha256()
                    for i in range(96):
                        origin = (4*(i-48), 4*((i*17) % 47 - 23))
                        digest.update(gen_worker.generate_chunk(origin)[1])
                    self.assertEqual(digest.hexdigest(), expected)


@unittest.skipUnless(STRICT, 'run this replay in the dedicated zero-window suite')
class TerrainReplayTests(unittest.TestCase):
    def tearDown(self):
        assert_headless(self, image_modules=True)

    def make_scene(self):
        # Render assets, effects and audio are the adapters replaced here. Do
        # not call Scene.initScene(), create even a hidden window, or upload GL.
        scene = SimpleNamespace(allowEvents={'movePlayer': True}, fov=100,
                                block=dict.fromkeys(gen_worker.BLOCK_NAMES, (None,)*6),
                                blockSound=Mock(), particles=Mock(), droppedBlock=Mock(),
                                startPlayerPos=[0,-9000,0], texture={}, inventory_textures={})
        scene.block[envelope.MAILBOX] = (None,)*6
        scene.WIDTH, scene.HEIGHT = 854, 480
        scene.gui = Mock()
        scene.gui.renderer.measure_text.return_value = 80
        scene.hitTestEntity = lambda *args: None  # this route has no mobs
        with patch('game.world.BiomeColors.ColorMap._load'):
            scene.cubes = CubeHandler(None, scene.block, None, ('leaves_oak','tall_grass'), scene)
        self.addCleanup(scene.cubes.close)
        scene.player = Player(gl=scene)
        scene.player.inventory = Inventory(scene)
        with patch.object(DestroyBlock, 'loadTextures'):
            scene.destroy = DestroyBlock(scene)
        scene.worldGen = worldGenerator(scene, 7331)
        scene.light = Light(scene)
        self.addCleanup(scene.light.close)
        ports = {'appleskin','continuity','geckolib','iris','jade','mousetweaks',
                 'skinlayers3d','sound_physics_remastered','zoomify'}
        scene.mod_loader = ModLoader(gl=scene, source_filter=lambda p: Path(p).parent.name in ports)
        self.addCleanup(scene.mod_loader.close)
        self.assertEqual(set(scene.mod_loader.load_all()), ports, scene.mod_loader.failed_mods)
        scene.mod_loader.events.subscribe('block_added:' + envelope.MAILBOX, envelope.block_added)
        return scene

    def test_walk_jump_edit_stream_and_resume(self):
        scene = self.make_scene()
        gen, player = scene.worldGen, scene.player
        player.position = [1., 100., 1.]
        gen._parallel_failed = True  # bootstrap the initial spawn area synchronously
        gen.genChunk(player, max_chunks_per_call=13, time_budget=0)
        start = gen.find_safe_spawn(1, 1, radius=4)
        self.assertIsNotNone(start)
        player.position = list(start)
        player.hp = 20
        player.touch_input = SimpleNamespace(forward=1., strafe=0., sprint=True, jump=False, sneak=False)

        # Use the same initializer/entry/IPC as start.py, without importing the
        # interactive launcher in the parent *or* child. Warm during loading.
        with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn'),
                                 initializer=gen_worker.worker_init,
                                 initargs=(gen.seed, gen._noise_offsets, settings.CHUNK_SIZE,
                                           gen.MIN_Y, gen.MAX_Y, gen.SEA_LEVEL)) as pool:
            pool.submit(gen_worker.worker_generate, (128,128)).result(timeout=90)
            gen._parallel_complete = True
            gen._executor = pool
            player.rotation = [58., 90.]  # adjacent slope east of spawn
            _, site = scene.cubes.hitTest(start, player.get_sight_vector())
            self.assertIsNotNone(site)
            player.inventory.inventory[0] = [envelope.MAILBOX, 1]
            player.mouseEvent(3, 1/60)
            self.assertEqual(scene.cubes.name_at(site), envelope.MAILBOX)
            self.assertIn('envelope', scene.cubes.block_states[site])
            player.mouseEvent(1, 2.)
            self.assertNotIn(site, scene.cubes.cubes)
            # Compile the actual surface geometry/light channels up to the
            # GPU upload boundary. No graphics device is needed for meshing.
            ground = (start[0], round(start[1] - player.FEET_OFFSET - .5), start[2])
            section = scene.cubes.render_chunks[scene.cubes._get_chunk_key(ground)]
            with patch('game.graphics.DisposableBatch.add_compiled', autospec=True) as upload:
                section.rebuild()
            self.assertGreater(section.vertex_count, 0)
            self.assertEqual(section.vertex_count, sum(call.args[1].vertex_count for call in upload.call_args_list))
            player.rotation = [0., 0.]

            samples = []
            blocks = 0
            jumped = False
            # Fixed 60 Hz simulation, using Scene.genWorld's gameplay cadence.
            # Pace the input replay: with no drawing, 180 physics ticks can
            # otherwise elapse before the OS even schedules the IPC thread.
            epoch = time.perf_counter()
            for frame in range(180):
                if frame % 3 == 0:
                    t = time.perf_counter_ns()
                    _, added = gen.genChunk(player, max_chunks_per_call=1, max_blocks_per_call=256)
                    samples.append((time.perf_counter_ns()-t)/1e6)
                    blocks += added
                player.touch_input.jump = 2 <= frame < 5
                player.update(1/60)
                jumped |= player.dy > 0
                scene.cubes.process_block_updates()
                scene.cubes.update_redstone(1/60)
                scene.cubes.update_fluids(1/60)
                scene.light.update(1/60)
                scene.target_block, _ = scene.cubes.hitTest(player.position, player.get_sight_vector())
                for event in ('client_tick', 'camera_zoom', 'render_hud', 'render_world'):
                    scene.mod_loader.post(event, scene=scene, dt=1/60)
                until_next_tick = epoch + (frame+1)/60 - time.perf_counter()
                if until_next_tick > 0:
                    time.sleep(until_next_tick)
            self.assertTrue(jumped)
            self.assertLess(player.position[2], start[2] - 8)
            self.assertGreater(player.position[1], gen.MIN_Y)
            self.assertGreater(player.hp, 0)
            self.assertGreater(blocks, 0)
            self.assertFalse(scene.mod_loader.events.listener_errors)
            print(f'Terrain replay: 180 ticks, {blocks} blocks published during travel; '
                  f'stream call p50={statistics.median(samples):.3f} ms, '
                  f'p95={sorted(samples)[math.ceil(.95*len(samples))-1]:.3f} ms')

            # Force a known save point just after the *first* publication of a
            # new chunk. Waiting for the test fixture here is outside timed ticks.
            if gen._stream_future is not None:
                gen._stream_future.result(timeout=30)
                gen.genChunk(player, max_blocks_per_call=8, time_budget=1)
            gen.finish_partial_chunk()
            gen.genChunk(player, max_blocks_per_call=0, time_budget=1)
            if gen._stream_future is not None:
                gen._stream_future.result(timeout=30)
            gen.genChunk(player, max_blocks_per_call=8, time_budget=1)
            origin = gen._stream_origin
            self.assertIsNotNone(origin)
            self.assertNotIn(origin, gen.generated_chunks)
            chunk_cells = [p for p in scene.cubes.cubes
                           if origin[0] <= p[0] < origin[0]+4 and origin[1] <= p[2] < origin[1]+4]
            self.assertEqual(len(chunk_cells), 8)
            mined = chunk_cells[0]
            scene.cubes.remove(mined)
            marker = (origin[0], 160, origin[1])
            self.assertTrue(scene.cubes.add(marker, envelope.MAILBOX))
            with tempfile.TemporaryDirectory() as directory:
                save_world(directory, gen, scene)
                data = read_world(directory)
            self.assertIn(origin, data['generated_chunks'])
            self.assertNotIn(mined, data['blocks'])
            self.assertEqual(data['blocks'][marker], envelope.MAILBOX)
            resumed = self.make_scene()
            restore_world(resumed, data)
            self.assertEqual(resumed.player.position, player.position)
            self.assertEqual(resumed.player._nutrition.save(), player._nutrition.save())
            self.assertEqual(resumed.cubes.block_states[marker], scene.cubes.block_states[marker])
            self.assertEqual(resumed.worldGen.generated_chunks, gen.generated_chunks)
            self.assertNotIn(mined, resumed.cubes.cubes)


if __name__ == '__main__':
    unittest.main()
