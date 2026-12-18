"""Exercise the actual launcher in a hidden window against a disposable world."""

import errno
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import pyglet
pyglet.options['shadow_window'] = False


def main():
    os.environ['MINECRAFT_HEADLESS']='1'
    from tests import headless
    import settings
    from game.Mod.forge.mod_manager import ModManager
    from game.host import PygletHost
    from game.world.SaveManager import read_world
    from game.world.WorldLibrary import WorldLibrary
    from game.blocks.BlockEvent import openBlockInventory
    from pyglet.window import key

    original_pump=PygletHost.pump; original_manager=ModManager.__init__
    report={}; phase=0; started=perf_counter(); pos=base_icon=None
    with TemporaryDirectory() as directory:
        root=Path(directory); library=WorldLibrary(root/'saves'); entry=library.create_world('Checkpoint replay',7331)
        def manager(self,*args,**kwargs):
            original_manager(self,*args,**dict(kwargs,config_path=root/'mods.json',data_path=root/'mod-data'))

        def pump(host):
            nonlocal phase,pos,base_icon
            original_pump(host)
            g=sys.modules['minecraft_main_program']; s=g.scene; p=g.player; inv=p.inventory
            assert not host.window.visible
            if perf_counter()-started>150: raise AssertionError(f'launcher stalled in phase {phase}')
            if phase==0:
                assert g.start_new_game(entry);phase=1
            elif phase==1 and not g.IN_MENU:
                base_icon=s.inventory_textures['stone']
                report['starting_chunks']=s.worldGen.generated_count;report['spawn']=list(s.startPlayerPos)
                pos=(round(p.position[0])+4,145,round(p.position[2]));assert s.cubes.add(pos,'chest')
                openBlockInventory(p,s.cubes.cubes[pos],s); chest=s.active_modal.slot_owner
                inv.inventory[0]=['package',3,{'owner':'replay'}];chest.click((1,0,0),100);chest.click((1,0,0),4)
                s.droppedBlock.addBlock((pos[0],146,pos[2]),'stone',count=7,pickup_delay=99)
                s.dayNight.total_ticks=58000;s.dayNight.update(0);s.dayNight.set_weather(.6)
                g.handler.on_key_press(key.F6,0);phase=2
            elif phase==2 and (root/'saves'/entry.folder/'world.dat').exists() and g.checkpoints.job is None:
                data=read_world(entry.path); assert data['block_states'][pos]['chest_items'][4][1]==3
                assert data['environment'][0]>=58000;report['quick_save']=True
                replace=os.replace; dest=Path(entry.path)/'world.dat'
                def no_space(src,dst):
                    if Path(dst)==dest: raise OSError(errno.ENOSPC,'simulated full disk')
                    return replace(src,dst)
                with patch('game.world.checkpoint_io.os.replace',side_effect=no_space):
                    assert g.quit_to_menu() is False and not g.IN_MENU
                    host.on_close();assert not host.closed and g.PAUSE
                report['both_failed_exits_kept_world']=True
                g.quit_to_menu();assert g.IN_MENU; assert g.start_new_game(library.entry(entry.path)); phase=3
            elif phase==3 and not g.IN_MENU:
                assert s.inventory_textures['stone'] is base_icon;report['base_textures_reused']=True
                assert s.cubes.state_at(pos)['chest_items'][4]==['package',3,{'owner':'replay'}]
                assert s.startPlayerPos==report['spawn'] and s.dayNight.weather_strength==.6
                assert not inv.pending_returns and not inv.draggingItem
                assert any(d.count==7 and d.name=='stone' for d in s.droppedBlock.pool.active())
                inv.inventory[0]=['stone',19];report['reload']=True; phase=4;host.on_close();assert host.closed
        with patch.object(PygletHost,'pump',pump),patch.object(ModManager,'__init__',manager),patch.object(settings,'OPTIONS_FILE',str(root/'options.json')):
            try: __import__('minecraft_main_program')
            except SystemExit as exc:
                if exc.code!=0: raise
        assert phase==4 and read_world(entry.path)['player']['inventory'][0]==['stone',19]
        assert (Path(entry.path)/'world.dat.bak').is_file();report['window_close_saved_latest']=True
    report['audio_loaded']='pyglet.media' in sys.modules;assert not report['audio_loaded']
    (headless.OUTPUT/'world_session.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print('PASS launcher checkpoint replay:',report)


if __name__=='__main__': main()
