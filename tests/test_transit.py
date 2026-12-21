"""CPU replay of railway construction/operation through real mod hooks."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import numpy as np
import pyglet
pyglet.options['shadow_window'] = False
from tests.strict_mode import STRICT, assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager
from game.blocks.CubeHandler import CubeHandler
from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.resourcepacks import ResourcePacks, texture_source
from game.world.worldGenerator import worldGenerator
from game.world.SaveManager import save_world, read_world, restore_world
from mods.mtr.geometry import vehicle_mesh, rail_mesh, scenery_mesh
from mods.mtr.network import Network
from mods.mtr.view import placements

PORTS = {'mtr','jsblock','londonunderground','londonundergroundtrains','russianmetro','tjmetro'}


@unittest.skipUnless(STRICT, 'requires zero-device simulation')
class TransitTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.clock = 0.

    def start(self, resources=None, disabled=(), extra=()):
        scene = SimpleNamespace(allowEvents={'movePlayer':True}, fov=100, WIDTH=854,HEIGHT=480,
              texture={}, inventory_textures={}, block={'stone':(None,)*6,'wire':(None,)*6},
              gui=Mock(), blockSound=Mock(), destroy=SimpleNamespace(destroyStage=-1),
              startPlayerPos=[0,-9000,0])
        with patch('game.blocks.CubeHandler.BiomeColorProvider'):
            scene.cubes = CubeHandler(None,scene.block,None,(),scene)
        self.addCleanup(scene.cubes.close)
        scene.player = Player(gl=scene)
        scene.player.hp = 20
        scene.player.inventory = Inventory(scene)
        scene.worldGen = worldGenerator(scene,42)
        m = ModManager(gl=scene, mods_path='mods', config_path=self.root/'prefs.json', clock=lambda:self.clock)
        self.addCleanup(m.close)
        enabled = PORTS.union(extra).difference(disabled)
        for key in m.enabled: m.enabled[key] = key in enabled
        scene.mod_loader=m.loader
        with patch('mods.mtr.transit.installed',return_value=resources or ResourcePacks(self.root/'none')):
            self.assertEqual(set(m.load_all()), enabled, m.loader.failed_mods)
        service = m.loader.api.services.get('mtr')
        return scene,m,service.__self__ if service else None

    def tearDown(self):
        assert_headless(self,image_modules=True)

    def test_build_ride_keyed_pulse_save_and_resume(self):
        s,m,t = self.start(); p=s.player; bus=m.loader
        a,mid,b = (0,63,0),(12,63,0),(12,63,16)
        # Obtain materials through the same K palette that is available in-game.
        bus.post('game_key',scene=s,symbol=ord('k'))
        bus.post('game_key',scene=s,symbol=65293)
        self.assertIn(['mtr_platform',16],p.inventory.inventory.values())
        for key in (ord('k'),65289,65289,ord('-'),65307): bus.post('game_key',scene=s,symbol=key)
        for pos,block in ((a,'mtr_platform'),(mid,'jsblock_buffer_stop'),(b,'tjmetro_platform_tj_1'),
                ((3,63,1),'russianmetro_moscow_new_ticket_machine'),((4,63,1),'tjmetro_ticket_barrier_tianjin'),
                ((1,63,1),'jsblock_departure_timer'),((0,63,2),'jsblock_operator_button')):
            self.assertTrue(s.cubes.add(pos,block))

        def click(pos, item=''):
            stack=[item,int(bool(item))]
            self.assertIn(True,bus.post('item_used',scene=s,player=p,stack=stack,slot=0,
                            block=pos,placement=(pos[0],pos[1]+1,pos[2]),entity=None))

        t.style='4thrail'
        for pos in (a,mid,mid,b): click(pos,'mtr_connector')
        t.stock='london_underground_1992_refit_cab_forward'
        for pos in (a,b): click(pos,'mtr_dashboard')
        car=t.network.cars[1]
        self.assertEqual(car.path,(a,mid,b))
        self.assertEqual(set(t.network.speed_limits.values()),{40.})
        click((3,63,1));click((4,63,1));self.assertNotIn((4,63,1),s.cubes.collidable)
        timer,button,wire=(1,63,1),(0,63,2),(0,63,3)
        self.assertEqual(t.departure_timer((0,63,5)),'0:10')
        self.assertEqual(t.departure_timer((0,63,6)),'')
        self.assertEqual(t.departure_timer(b),'')  # future arrival
        click(timer);self.assertEqual(s.gui.showText.call_args.args[0],'0:10')
        self.assertTrue(s.cubes.add((0,62,3),'stone'))
        self.assertTrue(s.cubes.add(wire,'wire'))
        click(button);self.assertEqual(s.cubes.state_at(button)['pressed_ticks'],0)
        click(button,'mtr_basic_driver_key')  # unissued/expired
        self.assertEqual(s.cubes.state_at(button)['pressed_ticks'],0)
        s.cubes.set_redstone_state(button,required_key3=False)
        click(button,'mtr_creative_driver_key');self.assertEqual(s.cubes.state_at(button)['pressed_ticks'],0)
        s.cubes.set_redstone_state(button,required_key3=True)
        click(button,'mtr_creative_driver_key');self.assertEqual(s.cubes.state_at(button)['pressed_ticks'],40)
        s.cubes.redstone.run(39);self.assertEqual(s.cubes.state_at(wire)['power'],15)
        s.cubes.redstone.run(1);self.assertEqual(s.cubes.state_at(wire)['power'],0)
        with patch('mods.mtr.transit.time.time_ns',return_value=50_000_000_000):
            for expiry,expected in ((49_999,0),(50_001,40)):
                t.item_used(s,p,['mtr_guard_key',1,{'expiry_time':expiry}],0,button,None,None)
                self.assertEqual(s.cubes.state_at(button)['pressed_ticks'],expected)
        click(a);self.assertIsNone(t.rider)  # doors are still closed on arrival
        t.client_tick(s,1.5)
        click(a);self.assertIsNone(t.rider)  # opening, but too narrow to board
        t.client_tick(s,1.5)
        click(a);self.assertEqual(t.rider,1)
        for frame in range(780):
            self.clock+=1/60; m.update(1/60)
            p.update(1/60)
            bus.post('client_tick',scene=s,dt=1/60)
            bus.post('render_world',scene=s,dt=1/60)
            bus.post('render_hud',scene=s,dt=1/60)
        self.assertGreater(p.position[0],11.)
        self.assertIn((4,63,1),s.cubes.collidable)
        self.assertTrue(any(job[0][0]=='vehicle' for job in placements(t.network,t.catalog,p.position)))
        bus.post('game_key',scene=s,symbol=ord('b'));self.assertTrue(t.alight)
        save_world(self.root/'world',s.worldGen,s)
        snapshot=read_world(self.root/'world')
        s2,m2,t2=self.start(); restore_world(s2,snapshot)
        self.assertEqual(t2.world_save(s2),t.world_save(s));self.assertFalse(m.event_errors)
        self.assertTrue(t2.alight)
        for _ in range(600):
            self.clock+=1/60;m2.update(1/60);m2.loader.post('client_tick',scene=s2,dt=1/60)
        self.assertIsNone(t2.rider)
        self.assertEqual(s2.player.position[::2],[b[0],b[2]])
        s2.cubes.remove(mid);self.assertFalse(t2.network.cars);self.assertFalse(t2.network.links)

    def test_scenery_palette_and_resave_with_providers_disabled(self):
        s,m,t = self.start(extra=('iris',)); support=(1,63,0);s.cubes.add(support,'mtr_platform')
        s.target_block=support
        for symbol in (65471,*map(ord,'central'),65293): t.game_key(s,symbol)
        self.assertEqual(t.network.nodes[support],'central')
        t.tab=4;t.menu=True
        for symbol in (ord('/'),*map(ord,'moscow_new_ticket_machine'),65293,65293):
            s.mod_loader.post('game_key',scene=s,symbol=symbol)
        self.assertEqual(t.object,'russianmetro_moscow_new_ticket_machine')
        # With the field closed, 'i' is once again Iris's normal shader hotkey.
        self.assertIn(True, s.mod_loader.post('game_key',scene=s,symbol=ord('i')))
        self.assertIn('Terrain shader:',s.gui.showText.call_args.args[0])
        self.assertTrue(t.item_used(s,s.player,['mtr_object_brush',1],0,support,None,None))
        self.assertTrue(any(job[0] == ('object',t.object,1) for job in placements(t.network,t.catalog,support)))
        save_world(self.root/'first',s.worldGen,s)
        without,_,_=self.start(disabled=PORTS)
        restore_world(without,read_world(self.root/'first'))
        save_world(self.root/'disabled',without.worldGen,without)
        restored,_,rt=self.start();restore_world(restored,read_world(self.root/'disabled'))
        self.assertEqual(rt.network.save(),t.network.save())
        self.assertEqual(restored.cubes.name_at(support),'mtr_platform')
        restored.cubes.remove(support);self.assertFalse(rt.network.objects)

    def test_optional_providers_and_model_formats(self):
        s,m,t = self.start()
        self.assertEqual((len(t.catalog.vehicles),len(t.catalog.rails),len(t.catalog.signs)),(468,13,327))
        self.assertEqual(len(t.catalog.objects),528)
        self.assertFalse(t.catalog.diagnostics)
        for load, entry in [(vehicle_mesh,t.catalog.vehicles['london_underground_1995_roundel']),
                    (vehicle_mesh,t.catalog.vehicles['london_underground_1992_refit_cab_forward']),
                    (vehicle_mesh,t.catalog.vehicles['minecart']),
                    (rail_mesh,t.catalog.rails['jcm_circular_tunnel']),
                    (scenery_mesh,t.catalog.objects['russianmetro_moscow_new_ticket_machine'])]:
            parts=load(t.catalog,entry);self.assertTrue(parts)
            for mesh,tex in parts:
                self.assertEqual(len(mesh.uvs),len(mesh.vertices))
                self.assertTrue(np.isfinite(mesh.vertices).all());self.assertLess(mesh.indices.max(),len(mesh.vertices))
            if entry.id.endswith('_cab_forward'):
                self.assertGreater(np.ptp(parts[0][0].vertices[:,2]),16)
        a,b=(0,0,0),(20,0,0); t.network.node(a,'A');t.network.node(b,'B');t.network.connect(a,b,'default_3d')
        n=t.network.dispatch(a,b,'london_underground_1995_roundel')
        car=t.network.cars[n];m.set_enabled('londonunderground',False)
        t.client_tick(s,.1);self.assertEqual(car.dwell,10.)
        self.assertIn('london_underground_1992_refit_cab_forward',t.catalog.vehicles)
        self.assertTrue(m.set_enabled('londonunderground',True).ok);t.client_tick(s,.1);self.assertLess(car.dwell,10.)
        m.set_enabled('mtr',False);self.assertFalse(m.loader.loaded_mods)
        self.assertNotIn('mtr_platform',s.block)

    def test_folder_and_zip_override_real_loader_and_catalog(self):
        root=self.root/'packs';assets=root/'01-base'/'assets'
        (assets/'minecraft/textures/block').mkdir(parents=True)
        (assets.parent/'pack.mcmeta').write_text('{"pack":{}}')
        (assets/'minecraft/textures/block/stone.png').write_bytes(b'folder asset')
        obj=b'v 0 0 0\nv 0 1 0\nv 1 0 0\nf -3 -2 -1\n'
        row=dict(id='test_vehicle',name='Test',models=[dict(modelResource='test:models/car.obj')])
        with ZipFile(root/'02-top.zip','w') as archive:
            for path,data in {'pack.mcmeta':'{"pack":{}}','assets/minecraft/textures/block/stone.png':b'zip asset',
                 'assets/mtr/mtr_custom_resources.json':json.dumps({'vehicles':[row]}),
                 'assets/test/models/car.obj':obj}.items(): archive.writestr(path,data)
        packs=ResourcePacks(root);self.addCleanup(packs.close)
        self.assertEqual(texture_source('textures/blocks/stone.png',packs).read(),b'zip asset')
        self.assertEqual(texture_source('textures/items/bucket.png',packs),'textures/items/bucket.png')
        _,_,t=self.start(packs)
        self.assertEqual(vehicle_mesh(t.catalog,t.catalog.vehicles['test_vehicle'])[0][0].indices.tolist(),[0,1,2])
        with self.assertRaises(ValueError): packs.find('mtr:../external')
        (root/'enabled.json').write_text('["01-base"]')
        chosen=ResourcePacks(root);self.addCleanup(chosen.close)
        self.assertEqual(texture_source('textures/blocks/stone.png',chosen).read(),b'folder asset')
        self.assertIsNone(chosen.find('mtr:mtr_custom_resources.json'))

    def test_route_prefers_shorter_path_and_missing_link_is_rejected(self):
        g=Network(); a,b,c,d=(0,0,0),(1,0,0),(0,0,8),(3,0,0)
        for pos in (a,b,c,d):g.node(pos,str(pos))
        with self.assertRaises(ValueError): g.dispatch(a,d,'test')
        for x,y in ((a,c),(c,d),(a,b),(b,d)):g.connect(x,y,'test')
        self.assertEqual(g.route(a,d),(a,b,d))

    def test_asymmetric_car_sections_bounds_and_direction(self):
        # A one-face mesh keeps position errors visible; a centered/symmetric
        # full-size model can still look plausible with the wrong axis signs.
        model, props, defs = Mock(), Mock(), Mock()
        model.name = 'car.bbmodel'
        model.json.return_value = dict(elements=[dict(uuid='panel', **{'from':[0,0,0],'to':[2,2,1]},
                                  faces={'north':{'uv':[0,0,2,2]}})],
                                  outliner=[{'name':'panel','children':['panel']}])
        defs.json.return_value = {'positionDefinitions':[dict(name='pair',positions=[dict(x=2,y=2,z=5)],
                                        positionsFlipped=[dict(x=6,y=6,z=7)]),dict(name='extra',positions=[{}])]}
        parts = [dict(names=['panel'], positionDefinitions=['pair']),
                 dict(names=['panel'], positionDefinitions=['extra'],type='FLOOR'),
                 dict(names=['panel'], positionDefinitions=['extra'],condition='ON_ROUTE_BACKWARDS'),
                 dict(names=['panel'], positionDefinitions=['extra'],condition='DOORS_OPENED')]
        props.json.return_value = {'parts':parts,'modelYOffset':1}
        catalog = Mock(); catalog.resolve.side_effect=lambda _,key:{'car':model,'props':props,'defs':defs}[key]
        entry = SimpleNamespace(data={'models':[dict(modelResource='car',modelPropertiesResource='props',positionDefinitionsResource='defs')]})
        normal = vehicle_mesh(catalog,entry)[0][0].vertices
        self.assertEqual(len(normal),8)  # two faces, no FLOOR or conditionally hidden panels
        np.testing.assert_allclose((normal[4:].mean(0)-normal[:4].mean(0))*16, [6,-4,2])
        self.assertEqual(len(vehicle_mesh(catalog,entry,True,True)[0][0].vertices),16)
