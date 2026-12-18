"""Measure save and walking costs in disposable, generated terrain (no GL/audio)."""
import json
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import pyglet
pyglet.options['shadow_window']=False
pyglet.options['headless']=True
pyglet.options['audio']=('silent',)
from game.world import gen_worker, SaveManager
from game.world.worldGenerator import worldGenerator
from game.blocks.CubeHandler import CubeHandler
from game.entity.Player import Player
from game.entity.Inventory import Inventory


def run():
    s=SimpleNamespace(block=dict.fromkeys(gen_worker.BLOCK_NAMES,(None,)*6),allowEvents={'movePlayer':True},
                      startPlayerPos=[0,-9000,0],fov=90,blockSound=SimpleNamespace(playStepSound=lambda *a,**k:None))
    with patch('game.blocks.CubeHandler.BiomeColorProvider'):
        s.cubes=CubeHandler(None,s.block,None,(),s)
    try:
        w=s.worldGen=worldGenerator(s,7331); w._parallel_failed=True
        w._gen_fast_sequential(64)
        p=s.player=Player(gl=s); p.inventory=Inventory(s); p.hp=20
        spawn=w.find_safe_spawn(0,0,20,True); s.startPlayerPos=spawn; p.position=spawn.copy()
        p.touch_input=SimpleNamespace(forward=.6,strafe=0.,jump=False,sneak=False,sprint=False)
        times=[]
        for _ in range(7):
            p.position=spawn.copy(); start=perf_counter()
            for frame in range(50): p.updatePosition(1/60)
            times.append((perf_counter()-start)*1000/50)
        with TemporaryDirectory() as dest:
            saves=[]; reads=[]; captures=[]; compact_reads=[]
            for _ in range(5):
                start=perf_counter(); path=SaveManager.save_world(dest,w,s); saves.append((perf_counter()-start)*1000)
                start=perf_counter(); data=SaveManager.read_world(dest); reads.append((perf_counter()-start)*1000)
                assert len(data['blocks'])==len(s.cubes.cubes)
                if hasattr(SaveManager,'capture_world'):
                    start=perf_counter(); SaveManager.capture_world(w,s); captures.append((perf_counter()-start)*1000)
                    start=perf_counter(); SaveManager.read_world(dest,compact=True); compact_reads.append((perf_counter()-start)*1000)
            return dict(blocks=len(s.cubes.cubes),bytes=Path(path).stat().st_size,save_ms=round(statistics.median(saves),2),
                        read_ms=round(statistics.median(reads),2),walk_ms_per_tick=round(statistics.median(times),4),
                        capture_ms=round(statistics.median(captures),3) if captures else None,
                        launcher_read_ms=round(statistics.median(compact_reads),2) if compact_reads else None)
    finally: s.cubes.close()


if __name__=='__main__': print(json.dumps(run()))
