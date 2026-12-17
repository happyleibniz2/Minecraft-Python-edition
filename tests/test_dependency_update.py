"""Integration replay for the ten-JAR snapshot (no window or audio device)."""

from collections import deque
from concurrent.futures import Future
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

import numpy as np
import pyglet
pyglet.options['shadow_window']=False
from tests.strict_mode import STRICT,assert_headless,configure_pyglet
configure_pyglet(pyglet)
from game.Mod.forge.mod_manager import ModManager
from game.blocks.CubeHandler import CubeHandler
from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.world.worldGenerator import worldGenerator
from game.world import gen_worker
from game.world.SaveManager import save_world,read_world

MODS={'fabric-api','fabric-language-kotlin','glitchcore','terrablender','biomesoplenty','libipn',
      'inventoryprofilesnext','c2me','distanthorizons','lambdynlights'}


@unittest.skipUnless(STRICT,'run with the strict headless suite')
class DependencyUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp=Path(tmp.name)
        self.s=s=SimpleNamespace(block=dict.fromkeys(gen_worker.BLOCK_NAMES,(None,)*6),texture={},inventory_textures={},
             gui=Mock(),worldGen=None,allowEvents={},mod_alpha_textures=set(),updateEvents=[],host=SimpleNamespace(mouse_pos=(0,0)),startPlayerPos=[0,-9000,0])
        with patch('game.blocks.CubeHandler.BiomeColorProvider'): s.cubes=CubeHandler(None,s.block,None,(),s)
        self.addCleanup(s.cubes.close); s.worldGen=worldGenerator(s,7331)
        s.player=Player(gl=s); s.player.inventory=Inventory(s); s.player.hp=20
        s.gui.GUI_TEXTURES={'inventory_window':SimpleNamespace(width=352,height=322)}
        s.player.inventory.initWindow()
        self.m=m=ModManager(gl=s,mods_path='mods',config_path=self.tmp/'prefs.json'); self.addCleanup(m.close)
        self.bus=s.mod_loader=m.loader
        for k in m.enabled: m.enabled[k]=k in MODS
        self.assertEqual(set(m.load_all()),MODS,m.loader.failed_mods)

    def tearDown(self):
        self.assertFalse(self.m.event_errors,self.m.event_errors); assert_headless(self,image_modules=True)

    def test_seeded_biome_volume_stream_save_and_provider_removal(self):
        s=self.s; w=s.worldGen; origin=(-448,-384); w._configure_fastgen()
        self.assertEqual(w.sample_biome(*origin),'volcanic_plains')
        _,base=gen_worker.generate_chunk(origin); decorated,palette=w._surface_volume(origin,base)
        made=dict(gen_worker.block_entries(origin,decorated,palette,w.MIN_Y))
        self.assertIn('biomesoplenty_black_sand',made.values())
        # A nonblocking stream can save/unload partway through publication.
        w.queue=deque([origin]); w.queued_chunks={origin}; w._last_queue_center=origin; w._parallel_failed=True
        w._stream_chunk(1,17,None); self.assertIsNotNone(w._stream_cursor)
        self.assertTrue(self.m.set_enabled('terrablender',False).ok)
        self.assertNotIn('biomesoplenty',self.bus.loaded_mods); self.assertIsNone(w._stream_cursor)
        self.assertEqual({p:c.name for p,c in s.cubes.cubes.items()},made)
        self.assertNotEqual(w.sample_biome(*origin),'volcanic_plains')
        save_world(self.tmp/'save',w,s); snapshot=read_world(self.tmp/'save'); self.assertEqual(snapshot['blocks'],made)
        self.assertTrue(self.m.set_enabled('terrablender',True).ok); self.m.set_enabled('biomesoplenty',True)
        self.assertEqual(w.sample_biome(*origin),'volcanic_plains')
        self.assertEqual(w.sample_biome(-512,-384),'lavender_field')
        self.assertEqual(w.sample_biome(-512,-288),'redwood_forest')

    def test_sort_lock_profiles_refill_and_save_restore(self):
        s=self.s; inv=s.player.inventory; slots=inv.inventory; win=inv.window
        slots[9]=['package',3,{'to':'A'}]; slots[10]=['stone',7]; slots[11]=['package',4,{'to':'A'}]
        slots[12]=['package',2,{'to':'B'}]; slots[13]=['iron_pickaxe',1]; inv.durability[13]=17
        win.show(); win.cell_at=lambda pos:10; win.handle_key(ord('l'),2); win.handle_key(ord('s'),2)
        self.assertEqual(slots[10],['stone',7]); self.assertEqual(slots[9],['iron_pickaxe',1]); self.assertEqual(inv.durability,{9:17})
        self.assertEqual(slots[11],['package',7,{'to':'A'}]); self.assertEqual(slots[12][2],{'to':'B'})
        slots[0]=['iron_pickaxe',1]; inv.durability[0]=42; win.handle_key(ord('1'),3)
        slots[0]=['',0]; inv.durability.pop(0); win.handle_key(ord('1'),2); self.assertEqual(inv.durability,{0:17})
        win.visible=False; s.active_modal=None; profile=self.bus.api.services['inventoryprofilesnext']()
        slots[0]=['package',1,{'to':'A'}]; inv.durability.pop(0); profile.tick(s,.1); slots[0]=['',0]; profile.tick(s,.1)
        self.assertEqual(slots[0],['package',7,{'to':'A'}]); self.assertEqual(slots[11],['',0]); self.assertEqual(slots[12][1],2)
        saved=profile.save(s); self.bus.post('world_reset',scene=s); self.assertFalse(profile.locks)
        self.bus.post('world_load',scene=s,data={'inventoryprofilesnext':saved},data_by_owner=True); self.assertEqual(profile.locks,{10}); self.assertIn('1',profile.pages)

    def test_moving_lights_and_lod_do_not_modify_the_world(self):
        s=self.s;p=s.player;p.position=[0,72,0]; inv=p.inventory; inv.inventory[0]=['torch',1]; p.in_water=False
        s.droppedBlock=SimpleNamespace(blocks={0:SimpleNamespace(name='glowstone',position=(50,72,0))})
        lights=s.moving_lights; lod=s.distant_terrain
        self.bus.post('client_tick',scene=s,dt=.05); self.assertEqual(lights.level(p.position),14)
        self.assertAlmostEqual(lights.level((3.875,72,0)),6.5);self.assertEqual(lights.level((50,72,0)),15)
        p.in_water=True;lights.tick(s,.05);self.assertEqual(lights.level(p.position),0);p.in_water=False
        while lod.pending: lod.update(s,.05)
        self.assertGreater(len({t[2] for t in lod.cache}),2); self.assertFalse(s.worldGen.generated_chunks); self.assertFalse(s.cubes.cubes)
        self.assertTrue(any(self.bus.post('game_key',scene=s,symbol=65477))); self.assertFalse(lod.enabled)
        self.assertTrue(self.m.set_enabled('fabric-api',False).ok);self.assertFalse(hasattr(s,'moving_lights'));self.assertFalse(hasattr(s,'distant_terrain'))

    def test_prefetch_is_bounded_reused_and_cancelled(self):
        s=self.s; w=s.worldGen; w._configure_fastgen(); w._queue_around((0,66,0)); w._parallel_complete=True
        class Worker:
            def __init__(self): self.calls=[]
            def submit(self,fn,origin):
                f=Future();self.calls.append((origin,f));return f
            def shutdown(self,**kw): pass
        worker=w._executor=Worker(); self.addCleanup(w._shutdown_executor)
        w._stream_chunk(1,1,None); self.assertEqual(len(worker.calls),4)
        first=w._stream_origin;worker.calls[0][1].set_result(gen_worker.worker_generate(first));w._stream_chunk(1,8192,None)
        self.assertIn(first,w.generated_chunks);w._stream_chunk(1,1,None)
        self.assertEqual(len([p for p,f in worker.calls if p==w._stream_origin]),1)
        pending=list(w._prefetch.values());self.m.set_enabled('c2me',False);self.assertTrue(all(f.cancelled() for f in pending))
