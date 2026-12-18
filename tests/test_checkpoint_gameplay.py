"""Crash/retry, isolation, lost-item and terrain-boundary regressions without a device."""

import errno
import os
import pickle
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pyglet
pyglet.options['shadow_window']=False
from tests.strict_mode import STRICT, configure_pyglet, assert_headless
configure_pyglet(pyglet)
from game.blocks.BlockEvent import openBlockInventory
from game.blocks.CubeHandler import CubeHandler
from game.blocks.ItemPool import ItemEntityPool
from game.blocks.droppedBlock import droppedBlock
from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.world.DayNightCycle import DayNightCycle
from game.world.Checkpoints import Checkpoints
from game.world.SaveManager import save_world, read_world, restore_world
from game.world.WorldLibrary import WorldLibrary
from game.world.checkpoint_io import UnsupportedVersion, write_world
from game.world.worldGenerator import worldGenerator


@unittest.skipUnless(STRICT, 'run in strict no-device suite')
class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.path=Path(tmp.name)/'world'

    def scene(self):
        class Sheep:
            SAVE_KIND='sheep'
            def __init__(self,scene): self.is_dead=False
        s=SimpleNamespace(block=dict.fromkeys(('stone','torch','water','chest','crafting_table'),(None,)*6),
              inventory_textures={},allowEvents={'movePlayer':True}, fov=90, updateEvents=[],gui=Mock(),blockSound=Mock(),
              startPlayerPos=[2,67,2],entity=[],dayNight=DayNightCycle(),deathScreen=lambda:None)
        s.gui.GUI_TEXTURES={'crafting_table':SimpleNamespace(width=352,height=322)}
        with patch('game.blocks.CubeHandler.BiomeColorProvider'): s.cubes=CubeHandler(None,s.block,None,(),s)
        self.addCleanup(s.cubes.close); s.worldGen=worldGenerator(s,123); s.player=Player(gl=s); s.player.hp=17
        s.player.inventory=Inventory(s); s.droppedBlock=droppedBlock(s); s.entity_types=lambda:{'sheep':Sheep}; s._register_entity=s.entity.append
        return s

    def tearDown(self): assert_headless(self,image_modules=True)

    def test_world_time_mob_chest_carried_stack_and_fluid_queue_round_trip(self):
        s=self.scene(); p=s.player; inv=p.inventory; pos=(-5,66,-2)
        s.cubes.add(pos,'chest');openBlockInventory(p,s.cubes.cubes[pos],s); chest=s.active_modal.slot_owner
        inv.inventory[0]=['iron_pickaxe',1];inv.durability[0]=23
        chest.click((True,False,False),100);chest.click((True,False,False),9)
        chest.grid[2]=['letter',3,{'text':'keep me'}];inv.draggingItem=['dirt',4]
        s.cubes.place_water_source((4,66,2));s.cubes.block_updates.schedule((1,65,2),'block_change',delay=7,payload={'name':'stone'})
        s.dayNight.total_ticks=8*24000+16500; s.dayNight.update(0);s.dayNight.set_weather(.75)
        s.droppedBlock.addBlock((1,65,4),'letter',count=2,velocity=(1,2,3),pickup_delay=.8,metadata={'to':'home'})
        mob=s.entity_types()['sheep'](s);mob.position=[4,66,3];mob.rotation=[0,43,0];mob.hp=6;mob.dy=-1;mob.wool_color='blue';mob.sheared=True;s.entity.append(mob)
        p.position=[10,70,-3];p.dy=-1.25;p.fall_distance=2.;p.cameraType=3
        save_world(self.path,s.worldGen,s)
        restored=self.scene(); data=read_world(self.path,compact=True);self.assertNotIn('blocks',data)
        restore_world(restored,data); r=restored.player; ri=r.inventory
        self.assertEqual(restored.startPlayerPos,[2,67,2]);self.assertEqual((r.position,r.hp,r.dy,r.cameraType),([10,70,-3],17,-1.25,3))
        self.assertEqual(restored.dayNight.total_ticks,s.dayNight.total_ticks);self.assertEqual(restored.dayNight.weather_strength,.75)
        self.assertEqual(restored.cubes.fluid_queue,s.cubes.fluid_queue);self.assertEqual(restored.cubes.block_updates.snapshot(),s.cubes.block_updates.snapshot())
        self.assertEqual([(o.hp,o.wool_color,o.sheared,o.position) for o in restored.entity],[(6,'blue',True,[4,66,3])])
        d=next(restored.droppedBlock.pool.active());self.assertEqual((d.name,d.count,d.metadata,d.velocity,d.pickup_delay),('letter',2,{'to':'home'},[1,2,3],.8))
        self.assertEqual(ri.draggingItem,['dirt',4]);self.assertFalse(ri.pending_returns)
        openBlockInventory(r,restored.cubes.cubes[pos],restored); chest=restored.active_modal.slot_owner
        chest.click((True,False,False),101);chest.click((True,False,False),9);chest.click((True,False,False),100)
        self.assertEqual(ri.inventory[0],['iron_pickaxe',1]);self.assertEqual(ri.tool_durability(0),23)
        restored.cubes.remove(pos);self.assertIsNone(restored.active_modal)
        self.assertEqual(sum(d.count for d in restored.droppedBlock.pool.active() if d.name=='letter'),5)

    def test_table_returns_real_inputs_with_full_inventory_and_death_pool_overflow(self):
        s=self.scene();inv=s.player.inventory;pos=(0,64,0);s.cubes.add(pos,'crafting_table')
        for i in inv.insert_order: inv.inventory[i]=['stone',64]
        openBlockInventory(s.player,s.cubes.cubes[pos],s);t=s.active_modal.slot_owner
        t.grid[1]=['package',3,{'owner':'Alex'}];t.grid[t.RESULT_SLOT]=['lamp',64]
        save_world(self.path,s.worldGen,s);self.assertEqual(t.grid[1][1],3)
        r=self.scene();restore_world(r,read_world(self.path));inv=r.player.inventory
        self.assertEqual(inv.pending_returns,[['package',3,{'owner':'Alex'}]])
        inv.inventory[9]=['',0];inv.reclaim_items();self.assertEqual(inv.inventory[9],['package',3,{'owner':'Alex'}]);self.assertFalse(inv.pending_returns)
        self.assertNotIn('lamp',[stack[0] for stack in inv.inventory.values()])
        r.droppedBlock.pool=ItemEntityPool(1);r.droppedBlock.blocks=r.droppedBlock.pool.blocks
        r.player.dead();self.assertEqual(len(r.droppedBlock.pool),1);self.assertEqual(next(r.droppedBlock.pool.active()).count,64)
        total=sum(v[1] for v in inv.pending_returns)+64;self.assertEqual(total,35*64+3)
        save_world(self.path,r.worldGen,r);second=self.scene();restore_world(second,read_world(self.path))
        self.assertFalse(second.player.playerDead);self.assertEqual(second.player.hp,20)
        self.assertEqual(second.startPlayerPos,[2,67,2]);self.assertEqual(second.player.position,second.worldGen.find_safe_spawn())

    def test_failed_replace_and_recovery_keep_last_good_generation(self):
        s=self.scene();p=s.player
        save_world(self.path,s.worldGen,s);p.hp=13;save_world(self.path,s.worldGen,s)
        primary=self.path/'world.dat';backup=self.path/'world.dat.bak'
        old_primary=primary.read_bytes();real_replace=os.replace
        def fail(src,dst):
            if Path(dst)==primary: raise OSError(errno.ENOSPC,'out of space')
            return real_replace(src,dst)
        p.hp=11
        with patch('game.world.checkpoint_io.os.replace',side_effect=fail),self.assertRaises(OSError): save_world(self.path,s.worldGen,s)
        self.assertEqual(primary.read_bytes(),old_primary);self.assertEqual(read_world(self.path)['player']['hp'],13)
        primary.write_bytes(old_primary[:-8]);good_backup=backup.read_bytes()
        data=read_world(self.path); self.assertTrue(data['_used_backup']);self.assertEqual(data['player']['hp'],13)
        restored=self.scene();restore_world(restored,data);save_world(self.path,restored.worldGen,restored);self.assertEqual(backup.read_bytes(),good_backup)
        primary.unlink();self.assertTrue(WorldLibrary(self.path.parent).entry(self.path).has_save)
        self.assertTrue(read_world(self.path)['_used_backup'])
        primary.write_bytes(pickle.dumps({'version':99,'blocks':{}}))
        with self.assertRaises(UnsupportedVersion): read_world(self.path)

    def test_async_snapshot_isolated_and_final_flush_is_newer(self):
        s=self.scene();s.cubes.add((1,60,1),'stone'); inv=s.player.inventory
        inv.inventory[0]=['package',1,{'address':'before'}];w=s.worldGen;w.generated_chunks.add((0,0))
        times=[0.];check=Checkpoints(interval=1.,clock=lambda:times[0]);self.addCleanup(check.close)
        started,release=Event(),Event()
        def slow(*args):
            started.set();self.assertTrue(release.wait(5));return write_world(*args)
        with patch('game.world.Checkpoints.write_world',side_effect=slow):
            times[0]=2;self.assertIsNone(check.tick(self.path,w,s,'Home'));self.assertTrue(started.wait(5))
            try:
                inv.inventory[0][2]['address']='after';s.cubes.remove((1,60,1));s.cubes.add((2,60,1),'stone');check.manual=True
                self.assertIsNone(check.tick(self.path,w,s,'Home'));self.assertFalse(check.job[0].done())
            finally: release.set()
            check.flush(self.path,w,s,'Home')
        latest=read_world(self.path);self.assertEqual(latest['player']['inventory'][0][2],{'address':'after'}); self.assertEqual(latest['blocks'],{(2,60,1):'stone'})
        (self.path/'world.dat').unlink();earlier=read_world(self.path);self.assertEqual(earlier['player']['inventory'][0][2],{'address':'before'});self.assertEqual(earlier['blocks'],{(1,60,1):'stone'})

    def test_unloaded_frontier_holds_then_releases_and_does_not_hide_real_falls(self):
        s=self.scene();w=s.worldGen;p=s.player;w.guard_unloaded=True;w.generated_chunks={(0,0)}
        p.position=[3.45,80.,0];p.dy=-2.;p.move(.02,.2,0,0)
        self.assertTrue(p.waiting_for_terrain);self.assertAlmostEqual(p.position[0],3.45)
        p.position=[4,80,0];before=list(p.position);fall=p.fall_distance
        p.move(.05,.2,0,0);self.assertEqual(p.position,before);self.assertEqual(p.fall_distance,fall)
        w.generated_chunks.add((4,0));p.move(.05,.2,0,0);self.assertGreater(p.position[0],4);self.assertLess(p.position[1],80)

    def test_tap_before_landing_and_jump_just_off_an_edge(self):
        s=self.scene(); p=s.player; s.cubes.add((0,63,0),'stone');floor=63.5+p.FEET_OFFSET
        p.position=[0,floor+.12,0];p.dy=-3;p.queue_jump()
        for _ in range(6): p.updatePosition(.016)
        self.assertGreater(p.dy,0);self.assertGreater(p.position[1],floor)
        p.position=[0,floor,0];p.dy=0;p.updatePosition(.016)
        s.cubes.remove((0,63,0));p.queue_jump();p.updatePosition(.016)
        self.assertGreater(p.dy,0)
        p.dy=-1;p.queue_jump();p.updatePosition(.016);self.assertLess(p.dy,0)  # grace consumed

    def test_failing_mod_save_does_not_publish_or_disable_retries(self):
        from game.Mod.forge.mod_loader import EventBus
        s=self.scene();save_world(self.path,s.worldGen,s);prior=(self.path/'world.dat').read_bytes()
        events=EventBus();s.mod_loader=SimpleNamespace(post=events.post)
        def faulty(scene): raise ValueError('incomplete profile')
        events.subscribe('world_save',faulty)
        with self.assertLogs(level='ERROR'):
            for _ in range(3):
                with self.assertRaisesRegex(ValueError,'world_save failed'): save_world(self.path,s.worldGen,s)
        self.assertEqual((self.path/'world.dat').read_bytes(),prior);self.assertIn(faulty,events.listeners['world_save'])
