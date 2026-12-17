"""Exercise actual YSM packs and JEI container events without a window or image decoder."""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from zipfile import ZipFile

import numpy as np
import pyglet
pyglet.options['shadow_window'] = False
from tests.strict_mode import STRICT, assert_headless, configure_pyglet
configure_pyglet(pyglet)

from game.Mod.forge.mod_manager import ModManager
from game.entity.Inventory import Inventory
from game.blocks.CraftingTable import CraftingTable
from mods.jei.mod import Panel
from mods.yes_steve_model.packs import Pack, discover, jar_models
from mods.yes_steve_model.rig import Rig


@unittest.skipUnless(STRICT, 'zero-device mod integration')
class PortTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp=Path(tmp.name)
        self.s = s = SimpleNamespace(allowEvents={},gui=Mock(),worldGen=SimpleNamespace(),
            block={'log_oak':None,'planks_oak':None,'crafting_table':None},texture={},inventory_textures={},
            host=SimpleNamespace(mouse_pos=(0,0)),updateEvents=[],WIDTH=854,HEIGHT=480)
        s.gui.GUI_TEXTURES={'inventory_window':SimpleNamespace(width=352,height=322),
                            'crafting_table':SimpleNamespace(width=352,height=322)}
        s.player=SimpleNamespace(gl=s,position=[0,5,0],cameraType=2,in_water=False,_has_support=lambda *p:True,
                                 is_sprinting=False,velocity_x=0.,velocity_z=0.,shift=0.,dy=0.,playerDead=False,is_spectator=False)
        s.player.inventory=Inventory(s); s.player.inventory.initWindow()
        m=self.m=ModManager(gl=s,mods_path='mods',config_path=self.tmp/'prefs.json')
        self.addCleanup(m.close); s.mod_loader=m.loader
        for key in m.enabled: m.enabled[key]=key in ('jei','yes_steve_model','geckolib')
        self.assertEqual(set(m.load_all()),{'jei','yes_steve_model','geckolib'},m.loader.failed_mods)
        self.ysm=m.loader.api.services['yes_steve_model'](); self.jei=m.loader.api.services['jei']()

    def tearDown(self):
        self.assertFalse(self.m.event_errors,self.m.event_errors); assert_headless(self,image_modules=True)

    def test_select_wear_animate_and_restore_real_archives(self):
        y=self.ysm; s=self.s; bus=self.m.loader
        bundled = {k:p for k,p in y.packs.items() if not k.startswith('local/')}
        self.assertEqual(y.model,'default'); self.assertEqual(set(bundled),{'alex','default','default_boy','steve'})
        for key,pack in bundled.items():
            rig,clips=pack.build(); self.assertGreater(len(rig.meshes),6)
            self.assertTrue(all(pack.png(tex) for tex in pack.textures))
            walk=clips['walk']; first=rig.matrices(walk.sample(.05)); later=rig.matrices(walk.sample(.35))
            self.assertTrue(any(not np.allclose(first[n],later[n]) for n in rig.meshes),key)
        for symbol in (ord('y'),ord('t'),65293): self.assertIn(True,bus.post('game_key',scene=s,symbol=symbol))
        self.assertEqual(y.texture,'blue')
        s.player.velocity_x=3; bus.post('client_tick',scene=s,dt=.1); self.assertEqual(y.state,'walk')
        saved = dict(bus.post('world_save',scene=s,include_owners=True))
        y.apply(None); bus.post('world_load',scene=s,data=saved,data_by_owner=True)
        self.assertEqual((y.model,y.texture),('default','blue'))
        self.m.set_enabled('geckolib',False); self.assertNotIn('yes_steve_model',bus.loaded_mods)
        self.assertEqual(s.worldGen._saved_mod_state['yes_steve_model'],saved['yes_steve_model'])

    def test_authoring_folder_texture_variants_and_bad_models(self):
        folder=self.tmp/'models'/'test'; folder.mkdir(parents=True)
        with ZipFile(self.ysm.packs['steve'].path) as z: z.extractall(folder)
        path=folder/'ysm.json'; doc=json.loads(path.read_bytes()); player=doc['files']['player']; player['texture']=[{'uv':player['texture'][0]}]
        path.write_text(json.dumps(doc)); pack=Pack(folder); self.assertTrue(pack.build()[0].meshes)
        player['model']['main']='../outside'; path.write_text(json.dumps(doc))
        candidates,issues=discover(self.tmp/'empty',folder.parent); self.assertFalse(candidates); self.assertEqual(len(issues),1)
        cyclic={'minecraft:geometry':[{'description':{'texture_width':64,'texture_height':64},'bones':[{'name':'a','parent':'a'}]}]}
        with self.assertRaises(ValueError): Rig(cyclic)

    def test_inventory_search_click_and_real_one_batch_craft(self):
        s=self.s; inv=s.player.inventory; win=inv.window; win.show(); j=self.jei
        for symbol in map(ord,'/crafting_table'): win.handle_key(symbol,0)
        win.handle_key(65293,0); self.assertEqual(j.results(),('crafting_table',))
        panel=Panel.layout(win); pos=panel.x+12,panel.y+61
        before=deepcopy(inv.inventory)
        win.handle_pointer((True,False,False),pos,0)
        self.assertEqual(j.focus,('crafting_table','recipes')); self.assertEqual(inv.inventory,before)
        inv.inventory[10]=['planks_oak',3,{'origin':'a'}]
        before=deepcopy(inv.inventory); win.handle_key(65293,0); self.assertEqual(inv.inventory,before)
        inv.inventory[11]=['planks_oak',1,{'origin':'b'}]; win.handle_key(65293,0)
        self.assertEqual(inv.inventory[inv.RESULT_SLOT],['crafting_table',1]); self.assertFalse(inv.draggingItem)
        self.assertEqual([inv.inventory[i][2]['origin'] for i in inv.GRID_SLOTS],['a','a','a','b'])
        inv.takeCraftingResult((True,False,False)); self.assertEqual(inv.draggingItem,['crafting_table',1]); inv.draggingItem=[]
        win.handle_key(65307,0); self.assertTrue(win.visible); self.assertIsNone(j.focus)
        win.handle_key(65307,0); self.assertFalse(win.visible)

    def test_uses_from_table_slot_and_live_registry_unload(self):
        s=self.s; inv=s.player.inventory; table=CraftingTable(s.player,None,s); win=table.window
        table.grid[0]=['log_oak',1]; win.cell_at=lambda pos:0
        win.handle_key(ord('u'),0); self.assertEqual(self.jei.focus,('log_oak','uses'))
        win.handle_key(65293,0); self.assertEqual(table.grid[table.RESULT_SLOT],['planks_oak',4])
        win.handle_key(65307,0); win.handle_key(ord('/'),0)
        self.assertFalse(self.jei.index.search('mach_drive'))
        s.inventory_textures['mach_drive']=None; s.mod_loader.api.item_owners['mach_drive']='projectmach'
        self.jei.sync(win); self.assertEqual(self.jei.index.search('@projectmach drive'),('mach_drive',))
        del s.inventory_textures['mach_drive']; del s.mod_loader.api.item_owners['mach_drive']; self.jei.sync(win)
        self.assertFalse(self.jei.index.search('@projectmach')); self.assertNotIn('mach_drive',self.jei.index.outputs)

    def test_follow_recipe_ingredients_back_and_restore_bookmark(self):
        s=self.s; j=self.jei; win=s.player.inventory.window; win.show(); j.sync(win)
        j.show('crafting_table','recipes'); panel=Panel.layout(win)
        s.host.mouse_pos=panel.x+12,panel.y+100  # first plank in the recipe diagram
        win.handle_key(ord('a'),0); win.handle_key(ord('r'),0)
        self.assertEqual(j.focus,('planks_oak','recipes')); self.assertEqual(len(j.results()),3)
        win.handle_key(65288,0); self.assertEqual(j.focus,('crafting_table','recipes'))
        data=dict(self.m.loader.post('world_save',scene=s,include_owners=True))
        self.m.loader.post('world_reset',scene=s); self.assertFalse(j.favorites)
        self.m.loader.post('world_load',scene=s,data=data,data_by_owner=True); win.handle_key(ord('b'),0)
        self.assertEqual(j.results(),('planks_oak',))

    def test_model_jar_player_assets_when_reference_is_available(self):
        jar=next(Path('mods_origin/compiled').glob('ysm-2.6.5-*.jar'),None)
        if jar is None: self.skipTest('optional upstream JAR not present')
        manifests=jar_models(jar); self.assertEqual(len(manifests),27)
        for prefix in manifests:
            with self.subTest(model=prefix):
                pack=Pack(jar,prefix); rig,clips=pack.build()
                sample=clips['walk'].sample(.25) if 'walk' in clips else {}
                self.assertTrue(all(np.isfinite(m).all() for m in rig.matrices(sample).values()))
                self.assertTrue(all(pack.png(tex) for tex in pack.textures))
