"""Exercise the installed client mods without importing a display/audio backend."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pyglet
pyglet.options['shadow_window'] = False
from tests.strict_mode import STRICT, assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager
from game.GUI.ModalWindow import ModalWindow
from game.blocks.CubeHandler import CubeHandler
from game.blocks.FluidState import SOURCE_WATER
from game.entity.Player import Player
from game.entity.Inventory import Inventory
from game.sound.BlockSound import BlockSound
from mods.skinlayers3d.mesh import build_skin
from mods.iris.mod import TerrainPacks, sources

PORTS = {'appleskin','continuity','geckolib','iris','jade','mousetweaks',
         'skinlayers3d','sound_physics_remastered','zoomify'}


@unittest.skipUnless(STRICT, 'client simulation uses the strict no-device runner')
class ClientPortsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scene = s = SimpleNamespace(allowEvents={'movePlayer':True}, fov=100,
            block=dict.fromkeys(('glass','stone','water'), (None,)*6), WIDTH=854, HEIGHT=480,
            gui=Mock(), light=SimpleNamespace(elapsed=1., enabled=True),
            host=SimpleNamespace(focused=True, keys_down=set(), mouse_pos=(0,0)),
            destroy=SimpleNamespace(destroyStage=-1), hitTestEntity=lambda *args: None)
        s.gui.renderer.measure_text.return_value = 75
        with patch('game.world.BiomeColors.ColorMap._load'):
            s.cubes = CubeHandler(None, s.block, None, ('glass',), s)
        self.addCleanup(s.cubes.close)
        s.player = Player(gl=s)
        s.player.inventory = Inventory(s)
        s.player.hp = 18
        self.manager = ModManager(gl=s, mods_path='mods', config_path=Path(self.tmp.name)/'prefs.json')
        self.addCleanup(self.manager.close)
        for key in self.manager.enabled:
            self.manager.enabled[key] = key in PORTS
        s.mod_loader = self.manager.loader
        self.assertEqual(set(self.manager.load_all()), PORTS, s.mod_loader.failed_mods)

    def tearDown(self):
        assert_headless(self, image_modules=True)

    def test_consumable_hud_acoustics_zoom_and_save(self):
        s, p = self.scene, self.scene.player
        bus = s.mod_loader
        bus.post('world_load', scene=s, data_by_owner=True, data={'appleskin':{'food':11,'saturation':1}})
        p.position = [0.,66.,0.]
        p.inventory.inventory[0] = ['venison', 2]
        p.mouseEvent(3, 1/60)
        self.assertEqual(p.inventory.inventory[0], ['venison',1])
        saved = dict(bus.post('world_save', scene=s, include_owners=True))['appleskin']
        self.assertEqual(saved['food'], 13)
        self.assertAlmostEqual(saved['saturation'], 2.2)

        # Plant a real wall, then inspect it with the same block pick used by the game.
        self.assertTrue(s.cubes.add((0,66,-2), 'stone'))
        s.target_block = s.cubes.hitTest(p.position, p.get_sight_vector())[0]
        self.assertEqual(s.target_block, (0,66,-2))
        BlockSound(s)._safe_set_volume(None, (0,66,-4))
        bus.post('render_hud', scene=s, dt=.1)
        labels = [call.args[0] for call in s.gui.renderer.text.call_args_list]
        self.assertIn('Stone', labels)
        self.assertTrue(any('Muffled' in label for label in labels))
        self.assertTrue(any('Food 13' in label for label in labels))

        s.host.keys_down.add(ord('x'))
        self.assertEqual(bus.post('game_scroll', scene=s, steps=1)[-1], True)
        self.assertAlmostEqual(bus.post('camera_zoom', scene=s, dt=1.)[0], 6.)
        s.host.keys_down.clear()
        self.assertEqual(bus.post('camera_zoom', scene=s, dt=1.)[0], 1.)
        self.assertFalse(any(bus.post('game_scroll', scene=s, steps=1)))
        s.host.keys_down.add(ord('x'))
        self.assertAlmostEqual(bus.post('camera_zoom', scene=s, dt=1.)[0], 4.)
        self.assertFalse(self.manager.event_errors)

    def test_modal_drags_and_wheel_are_single_transfers(self):
        s = self.scene
        inv = s.player.inventory
        modal = ModalWindow(s)
        modal.slot_owner, modal.clickEvent = inv, inv.windowClickEvent
        s.active_modal = modal
        modal.visible = True
        modal.cell_at = lambda pos: 1
        inv.inventory[0] = ['package', 5, {'text':'one'}]
        right = (False,False,True)
        modal.handle_gesture(right, 0)  # vanilla half pickup (3)
        modal.handle_gesture(right, 1)
        modal.handle_gesture(right, 2)
        modal.handle_gesture(right, 1)
        self.assertEqual(inv.draggingItem[1], 1)
        self.assertEqual(inv.inventory[1], ['package',1,{'text':'one'}])
        wheel = lambda steps: any(s.mod_loader.post('game_scroll', scene=s, steps=steps))
        self.assertTrue(wheel(-1));self.assertEqual(inv.inventory[1][1],1) # matching cursor blocks scroll
        inv.draggingItem = []
        inv.inventory[37] = ['package',1,{'text':'different'}]
        inv.inventory[40] = ['package',2,{'text':'one'}]
        self.assertTrue(wheel(-1))
        self.assertEqual(inv.inventory[37][1], 1)
        self.assertEqual(inv.inventory[40], ['package',3,{'text':'one'}])
        self.assertEqual(inv.inventory[1], ['',0])
        self.assertTrue(wheel(1));self.assertEqual(inv.inventory[1],['',0]) # no pulling into empty space
        inv.inventory[1] = ['package',1,{'text':'one'}]
        inv.inventory[38] = ['package',2,{'text':'one'}]
        self.assertTrue(wheel(1));self.assertEqual(inv.inventory[40][1],2) # pull last compatible input
        self.assertEqual(inv.inventory[1][1],2)
        inv.draggingItem = ['stone',63];inv.inventory[3]=['stone',4]
        from mods.mousetweaks.mod import slot_drag
        slot_drag(modal,3,(True,False,False))
        self.assertEqual((inv.inventory[3][1],inv.draggingItem[1]),(4,63))

    def test_table_wheel_crosses_inventories_without_losing_metadata(self):
        from game.blocks.CraftingTable import CraftingTable
        s = self.scene; inv = s.player.inventory
        s.updateEvents = []; s.gui.GUI_TEXTURES = {'crafting_table':Mock()}
        table = CraftingTable(s.player,None,s)
        data = {'destination':'Depot'}
        inv.inventory[4] = ['package',2,data]
        table.window.cell_at = lambda pos: table.HOTBAR_OFFSET+4
        self.assertTrue(any(s.mod_loader.post('game_scroll',scene=s,steps=-2)))
        self.assertEqual((table.grid[0],inv.inventory[4]),(['package',2,data],['',0]))
        table.window.cell_at = lambda pos: 0
        self.assertTrue(any(s.mod_loader.post('game_scroll',scene=s,steps=-1)))
        self.assertEqual((table.grid[0],inv.inventory[9]),(['package',1,data],['package',1,data]))
        for i in inv.insert_order: inv.inventory[i] = ['stone',64]
        s.droppedBlock = Mock()
        table.returnGridItems()
        s.droppedBlock.addBlock.assert_called_once_with(tuple(s.player.position),'package',count=1,metadata=data)

    def test_ctm_corner_changes_across_sections_and_unload(self):
        s = self.scene
        c = s.cubes
        center = (15,7,0)
        for p in (center,(16,7,0),(15,8,0)):
            c.add(p,'glass')
        tile = lambda: Path(c.get_face_texture(c.cubes[center], 5)).name
        self.assertEqual(tile(),'16.png')  # right + top, missing diagonal
        section = c.render_chunks[c._get_chunk_key(center)]
        section.dirty = False
        c.add((16,8,0),'glass')
        self.assertTrue(section.dirty)
        self.assertEqual(tile(),'37.png')
        c.remove((16,8,0))
        self.assertEqual(tile(),'16.png')
        self.manager.set_enabled('continuity', False)
        self.assertIsNone(c.get_face_texture(c.cubes[center], 5))

    def test_water_publication_shares_values_edits_are_local(self):
        c = self.scene.cubes
        c.add_generated_blocks({(x,0,0):'water' for x in range(64)}, defer_lighting=True)
        self.assertTrue(all(v is SOURCE_WATER for v in c.fluids.values()))
        c.add((0,0,0),'water',fluid_level=3,fluid_source=False)
        self.assertEqual(c.fluids[(0,0,0)].level, 3)
        self.assertIs(c.fluids[(1,0,0)], SOURCE_WATER)

    def test_skin_animation_dependency_and_exposed_pixel_walls(self):
        factory = self.manager.loader.api.services['geckolib']
        doc = {'animations':{'walk':{'loop':True,'animation_length':1,
               'bones':{'arm':{'rotation':{'0':[0,0,0],'1':[60,0,0]}}}}}}
        self.assertEqual(factory(doc,'walk').pose(1.5)['arm']['rotation'], (30,0,0))
        pixels = bytearray(64*64*4)
        for x in (8,40,41):  # one inner head pixel + two adjoining overlay pixels
            i = (8*64+x)*4
            pixels[i:i+4] = bytes((128,64,32,255))
        head = build_skin(pixels)['head']
        self.assertEqual(len(head), 1+2+6)
        self.assertLess(min(v[2] for _,face in head for v in face), -4)
        self.manager.set_enabled('geckolib',False)
        self.assertNotIn('geckolib',self.manager.loader.api.services)
        self.assertNotIn('skinlayers3d',self.manager.loader.loaded_mods)

    def test_pack_selection_expansion_and_compile_failure_fallback(self):
        packs = TerrainPacks(Path('shaderpacks'))
        self.assertTrue(packs.key(self.scene,ord('i')))
        self.assertIn('gl_Position',sources(packs.selected)[0])
        with patch('game.shader_utils.compile_shader_program',side_effect=RuntimeError('test compiler')), \
             patch('OpenGL.GL.glUseProgram') as use, self.assertLogs(level='ERROR'):
            self.scene.light.shader = 17
            packs.bind(self.scene)
        use.assert_called_once_with(17)
        self.assertIsNone(packs.selected)
