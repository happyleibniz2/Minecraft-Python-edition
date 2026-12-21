"""Opt-in desktop-GL acceptance run: python -m tests.verify_added_content [--allow-visible].

Uses one invisible native window, temporary mod preferences, and an in-memory
world. Does not launch the interactive menu or open a mixer. The catalog pass
uploads, draws and reads back every model, including both vehicle door poses.
"""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import statistics
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def open_host(stack, allow_visible):
    from tests import headless
    from game.host import PygletHost
    from OpenGL import GL

    try:
        host = headless.create_host(640, 360)
        GL.glClearColor(.25, .5, .75, 1.)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        pixel = np.frombuffer(GL.glReadPixels(32, 32, 1, 1, GL.GL_RGB, GL.GL_UNSIGNED_BYTE), np.uint8)
        require(np.max(np.abs(pixel.astype(int) - (64, 128, 191))) <= 1, f'hidden framebuffer: {pixel}')
    except Exception as exc:
        headless.shutdown()
        if not allow_visible:
            raise
        print(f'Hidden context unavailable ({exc}); using the requested visible fallback.')
        host = PygletHost(640, 360, caption='Minecraft verification', vsync=False, resizable=False)
        stack.callback(host.close)
    else:
        stack.callback(headless.shutdown)
    return host


class Replay:
    def __init__(self, scene, manager, advance, report):
        self.s = scene
        self.p = scene.player
        self.m = manager
        self.t = manager.loader.api.services['mtr'].__self__
        self.advance = advance
        self.report = report

    def hold(self, item, count=1):
        inv = self.p.inventory
        inv.inventory[inv.activeInventory] = [item, count] if item else ['', 0]
        return inv.inventory[inv.activeInventory]

    def models_recipes(self):
        """Draw real YSM models via the exclusive player pass; craft via the live JEI overlay."""
        from OpenGL import GL, GLU
        from mods.jei.mod import Panel
        from tests.headless import assert_no_gl_error, capture_back

        s,p,bus = self.s,self.p,self.m.loader
        y = bus.api.services['yes_steve_model'](); j = bus.api.services['jei']()
        w,h = s.host.size
        old_pos,old_rot,old_camera,old_spectator = p.position,p.rotation,p.cameraType,p.is_spectator
        p.position=[0,p.FEET_OFFSET,0]; p.rotation=[0,0]; p.cameraType=2; p.is_spectator=False
        GL.glViewport(0,0,w,h); GL.glUseProgram(0)
        GL.glMatrixMode(GL.GL_PROJECTION); GL.glLoadIdentity()
        GL.glOrtho(-1.55*w/h,1.55*w/h,-1.30,1.80,.1,15.)
        GL.glMatrixMode(GL.GL_MODELVIEW); GL.glLoadIdentity(); GLU.gluLookAt(1.0,1.0,-5,0,.98,0,0,1,0)
        GL.glDisable(GL.GL_FOG); GL.glEnable(GL.GL_DEPTH_TEST); GL.glDepthMask(True)
        GL.glReadBuffer(GL.GL_BACK); GL.glPixelStorei(GL.GL_PACK_ALIGNMENT,1)
        drawn={}; bg=(17,7,29); GL.glClearColor(*(c/255 for c in bg),1.)
        def pixels():
            self.advance(.05); GL.glClear(GL.GL_COLOR_BUFFER_BIT|GL.GL_DEPTH_BUFFER_BIT)
            require(bus.post('render_player',scene=s,dt=.05)==[True], 'YSM did not own the model pass')
            assert_no_gl_error('YSM '+str(y.model))
            frame=np.frombuffer(GL.glReadPixels(0,0,w,h,GL.GL_RGB,GL.GL_UNSIGNED_BYTE),np.uint8).reshape(h,w,3)
            require(not (np.any(frame[[0,-1],:]!=bg) or np.any(frame[:,[0,-1]]!=bg)),
                    'Verification camera clips '+str(y.model))
            return frame
        try:
            for ident,pack in y.packs.items():
                if ident.startswith('local/'): continue  # acceptance fixture uses the shipped packs
                previous=None
                for tex in pack.textures:
                    y.apply(ident,tex); y.state='walk'; y.elapsed=.05
                    first=pixels(); n=int(np.sum(np.any(first!=bg,axis=2)))
                    require(n>160,f'{ident}/{tex} not visible')
                    if previous is not None: require(np.any(previous!=first),f'{ident}: texture did not change')
                    previous=first; y.elapsed=.36
                    require(np.sum(np.any(first!=pixels(),axis=2))>20,f'{ident}: animation produced no visible change')
                    drawn[ident+'/'+tex]=n
            self.report['ysm_walk_draws']=drawn
            self.report['ysm_image']=str(capture_back(s.host,'ysm_walking.png'))
        finally:
            y.apply('default'); p.position,p.rotation,p.cameraType,p.is_spectator=old_pos,old_rot,old_camera,old_spectator

        inv=p.inventory; win=inv.window; win.show(); s.set2d()
        try:
            for key in '/crafting_table': win.handle_key(ord(key),0)
            win.handle_key(65293,0); panel=Panel.layout(win)
            s.host.mouse_pos=(panel.x+12,panel.y+61)
            win.handle_key(ord('r'),0); require(j.focus==('crafting_table','recipes'),'JEI ingredient focus')
            inv.inventory[10]=['planks_oak',4]; win.handle_key(65293,0)
            require(inv.inventory[inv.RESULT_SLOT]==['crafting_table',1],'JEI did not fill actual grid')
            s.gui.renderer.begin_frame(); GL.glClear(GL.GL_COLOR_BUFFER_BIT|GL.GL_DEPTH_BUFFER_BIT)
            win.drawWindow(); s.gui.renderer.render(); assert_no_gl_error('JEI overlay')
            self.report['jei_image']=str(capture_back(s.host,'jei_crafting.png'))
            inv.windowClickEvent((True,False,False),inv.RESULT_SLOT)
            require(inv.draggingItem==['crafting_table',1],'taking the JEI-filled recipe failed')
            self.report['jei_crafted']=inv.draggingItem.copy()
        finally: win.destroyWindow()

    def dependency_mods(self):
        from OpenGL import GL,GLU
        from game.graphics import FixedFunctionVertexList
        from tests.headless import assert_no_gl_error,capture_back
        import settings

        s,p=self.s,self.p; horizon=s.distant_terrain; lights=s.moving_lights
        w,h=s.host.size; old=p.position,p.is_spectator,p.in_water,p.cameraType
        previous_lighting=settings.DYNAMIC_LIGHTING
        quad=FixedFunctionVertexList(4,('v3f',(-1,-1,0,1,-1,0,1,1,0,-1,1,0)),
                                     ('t4f',(0,0,0,0,1,0,0,0,1,1,0,0,0,1,0,0)),('c4f',(1,1,1,1)*4))
        try:
            settings.DYNAMIC_LIGHTING=True
            p.is_spectator=p.in_water=False;p.cameraType=1;p.position=[0,0,0]
            # The preceding GUI uses a VAO; this isolated compatibility-pass
            # fixture supplies its own vertex layout, depth and alpha state.
            GL.glBindVertexArray(0);GL.glDisable(GL.GL_ALPHA_TEST);GL.glEnable(GL.GL_DEPTH_TEST);GL.glDepthFunc(GL.GL_LESS)
            GL.glViewport(0,0,w,h); GL.glReadBuffer(GL.GL_BACK); GL.glClearColor(0,0,0,1)
            GL.glMatrixMode(GL.GL_PROJECTION); GL.glLoadIdentity(); GL.glOrtho(-1,1,-1,1,-1,1)
            GL.glMatrixMode(GL.GL_MODELVIEW); GL.glLoadIdentity(); GL.glDisable(GL.GL_CULL_FACE); GL.glDisable(GL.GL_BLEND)
            GL.glDepthMask(True); s.light.set_environment((0,0,0),100,200);s.light.set_sky_brightness(.08)
            def sample(item):
                self.hold(item); lights.tick(s,.05);GL.glClear(GL.GL_COLOR_BUFFER_BIT|GL.GL_DEPTH_BUFFER_BIT)
                tex=s.inventory_textures['stone'].get_texture(); GL.glActiveTexture(GL.GL_TEXTURE0);GL.glBindTexture(tex.target,tex.id)
                require(s.light.begin_render(),'light shader unavailable');quad.draw(GL.GL_QUADS);s.light.end_render()
                return float(np.frombuffer(GL.glReadPixels(w//2-8,h//2-8,16,16,GL.GL_RGB,GL.GL_UNSIGNED_BYTE),np.uint8).mean())
            dark=sample('stone');bright=sample('torch')
            require(bright>dark+12,f'moving torch had no visible effect ({dark}, {bright}); sources={lights.sources}, dead={p.playerDead}, '
                    f'scissor={GL.glIsEnabled(GL.GL_SCISSOR_TEST)}, alpha={GL.glIsEnabled(GL.GL_ALPHA_TEST)}, '
                    f'color mask={GL.glGetBooleanv(GL.GL_COLOR_WRITEMASK)}, vao={GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING)}')
            p.in_water=True;wet=sample('torch');require(abs(wet-dark)<1.,'submerged torch still lit the test surface')

            p.position=[-512,105,-384];p.in_water=False;s.light.set_sky_brightness(1.)
            horizon.update(s,0)
            while horizon.pending: horizon.update(s,0)
            GL.glMatrixMode(GL.GL_PROJECTION);GL.glLoadIdentity();GLU.gluPerspective(65,w/h,120,1000)
            GL.glMatrixMode(GL.GL_MODELVIEW);GL.glLoadIdentity();GLU.gluLookAt(*p.position,-512,64,-620,0,1,0)
            GL.glClearColor(.02,.04,.06,1.);GL.glClear(GL.GL_COLOR_BUFFER_BIT|GL.GL_DEPTH_BUFFER_BIT)
            def frame(): return np.frombuffer(GL.glReadPixels(0,0,w,h,GL.GL_RGB,GL.GL_UNSIGNED_BYTE),np.uint8).copy().reshape(h,w,3)
            before=frame();horizon.render(s,0); changed=int(np.sum(np.any(before!=frame(),axis=2)))
            require(changed>200,'no LOD terrain beyond 120 blocks');assert_no_gl_error('dependency mods')
            self.report['dependency_mods']=dict(torch_mean=bright,unlit_mean=dark,submerged_mean=wet,
                lod_pixels_beyond_120=changed,tiles=len(horizon.cache),image=str(capture_back(s.host,'distant_terrain.png')))
        finally:
            quad.delete();p.position,p.is_spectator,p.in_water,p.cameraType=old; settings.DYNAMIC_LIGHTING=previous_lighting

    def aim(self, pos, *, fluid=False):
        # A downward ray from outside the destination AABB: the normal player
        # picking code, not a preprogrammed hitTest return value, picks the face.
        self.p.position = [pos[0], pos[1] + 3.25, pos[2]]
        self.p.rotation = [90., 0.]
        self.p.dy = self.p.fall_distance = 0.
        self.p.shift = 0
        hit, _ = self.s.cubes.hitTest(self.p.position, self.p.get_sight_vector(), include_fluids=fluid)
        require(hit == pos, f'crosshair hit {hit} instead of {pos}')

    def click(self, pos, item='', *, fluid=False):
        self.aim(pos, fluid=fluid)
        stack = self.hold(item)
        self.advance(.1)
        self.p.mouseEvent(3, 1/60)
        return stack

    def place(self, pos, name):
        support = pos[0], pos[1]-1, pos[2]
        if support not in self.s.cubes.cubes:
            self.s.cubes.add(support, 'stone')
        self.click(support, name)
        require(self.s.cubes.name_at(pos) == name, f'{name} was not placed at {pos}')
        inv = self.p.inventory
        require(inv.inventory[inv.activeInventory][1] == 0, f'{name} not consumed')

    def blocks(self):
        from game.Items import can_harvest

        s, p = self.s, self.p
        result = self.report['block_actions'] = {}
        for i, name in enumerate(sorted(s.block)):
            # Separate cells so protected blocks can be left intact.
            pos = ((i % 12)*3, 160, (i//12)*3)
            if name == 'water':
                base = pos[0], pos[1]-1, pos[2]
                s.cubes.add(base, 'stone')
                self.click(base, 'water_bucket')
                require(s.cubes.fluids[pos].source, 'source placement')
                self.click(pos, 'bucket', fluid=True)
                require(pos not in s.cubes.fluids and p.inventory.inventory[0] == ['water_bucket', 1], 'source pickup')
                result[name] = 'bucket round trip'
                continue
            self.place(pos, name)
            self.aim(pos)
            self.hold('diamond_pickaxe')
            p.inventory.durability[0] = 100
            before = len(s.droppedBlock.blocks)
            seconds = s.destroy.get_break_time(name, 'diamond_pickaxe')
            if seconds is None:
                p.mouseEvent(1, 10.)
                require(s.cubes.name_at(pos) == name and s.destroy.destroyStage == -1, f'{name} protection')
                result[name] = 'protected'
                continue
            for step in range(math.ceil(seconds*60)+2):
                p.mouseEvent(1, 1/60)
                if s.cubes.name_at(pos) is None:
                    break
                if step == 0:
                    require(0 <= s.destroy.destroyStage < 10, f'{name}: no mining progress')
            require(pos not in s.cubes.cubes and pos not in s.cubes.collidable, f'{name}: still present')
            require(p.inventory.durability[0] == 99, f'{name}: durability')
            expected = int(name != 'tall_grass' and can_harvest('diamond_pickaxe', name))
            require(len(s.droppedBlock.blocks)-before == expected, f'{name}: incorrect drop count')
            if expected:
                dropped = next(reversed(s.droppedBlock.blocks.values()))
                require(dropped.name == ('sapling' if name == 'leaves_oak' else name), f'{name}: wrong drop')
            result[name] = 'placed and mined'
        s.droppedBlock.clear()

    def inventory(self, added_icons):
        from OpenGL import GL
        from tests.headless import assert_no_gl_error

        s, p = self.s, self.p
        pad = (5, 177, 1)
        s.cubes.add(pad, 'stone')
        p.position = [pad[0], pad[1]+.5+p.FEET_OFFSET, pad[2]]
        p.rotation = [90., 0.]
        inv = p.inventory.inventory
        for name in sorted(added_icons):
            icon = s.inventory_textures[name]
            require(icon is not None and GL.glIsTexture(icon.get_texture().id), f'{name}: no GPU texture')
            stack = self.hold(name)
            stack.append({'roundtrip': name})
            p.renderHeldItem()
            p.inventory.draw()
            s.gui.renderer.render()
            require(p.dropSelectedItem() and inv[0] == ['', 0], f'{name}: drop failed')
            # Throw straight down and wait out the real pickup delay. The pad
            # keeps the item at the player's feet; no inventory injection on pickup.
            for _ in range(11):
                s.droppedBlock.update(.1)
                s.stuffBatch.reset()
            require(inv[0] == [name, 1, {'roundtrip':name}], f'{name}: pickup lost item or metadata')
            assert_no_gl_error(name)
        self.report['mod_items_drawn_dropped_picked_up'] = sorted(added_icons)

        eggs = self.report['eggs_hatched'] = []
        captured = self.report['net_round_trips'] = []
        base = (0, 170, 0)
        s.cubes.add(base, 'stone')
        for name in sorted(s.spawn_egg_items):
            before = len(s.entity)
            self.click(base, name)
            require(len(s.entity) == before+1 and p.inventory.inventory[0][1] == 0, f'{name}: egg failed')
            mob = s.entity[-1]
            mob.update(1/60)
            s.set3d()
            p.updateView()
            mob.render(1/60)
            assert_no_gl_error(name)
            species = getattr(mob, 'species', None)
            if species and species.capturable and mob.width <= 1.4 and mob.height <= 1.5:
                # Aim horizontally through the live hitbox, not the voxel below it.
                bounds = mob.get_hitbox()
                x, y, z = ((bounds[i]+bounds[i+3])/2 for i in range(3))
                p.position, p.rotation = [x, y, z+2], [0., 0.]
                identity = mob.entity_id, mob.variant, mob.hp
                self.hold('capture_net')
                p.mouseEvent(3, 1/60)
                require(inv[0][0] == 'caught_entity' and mob.is_dead, f'{name}: capture failed')
                p.mouseEvent(3, 1/60)
                mob = s.entity[-1]
                require(inv[0] == ['capture_net',1] and (mob.entity_id,mob.variant,mob.hp) == identity,
                        f'{name}: release changed animal or lost net')
                captured.append(species.entity_id)
            mob.die()
            eggs.append(name)

    def route(self):
        from tests.headless import assert_no_gl_error, capture_back

        s, p, t = self.s, self.p, self.t
        a, via, b = (-12, 150, 0), (0, 150, 0), (0, 150, -16)
        counter, gate, stop, display = ((x, 150, 2) for x in (-12, -9, -6, -10))
        for pos, name in ((a, 'mtr_platform'), (via, 'jsblock_buffer_stop'), (b, 'tjmetro_platform_tj_1'),
                          (counter, 'russianmetro_moscow_new_ticket_machine'), (gate, 'tjmetro_ticket_barrier_tianjin'),
                          (stop, 'jsblock_operator_button'), (display, 'jsblock_departure_timer')):
            self.place(pos, name)
        def key(symbol):
            self.advance(.05)
            require(any(s.mod_loader.post('game_key', scene=s, symbol=symbol)), f'unhandled key {symbol}')

        # Choose the car via the actual builder search, mount a scenery model,
        # connect and dispatch through all three tool item-use handlers.
        stock = 'london_underground_1992_refit_cab_forward'
        for symbol in (ord('k'), 65289, ord('/'), *map(ord, stock), 65293, 65293): key(symbol)
        require(t.stock == stock, 'stock selection failed')
        self.click(via, 'mtr_object_brush')
        require(via in t.network.objects, 'brush did not mount scenery')
        self.click(via, 'mtr_object_brush')
        require(via not in t.network.objects, 'brush did not remove scenery')
        for pos in (a, via, via, b): self.click(pos, 'mtr_connector')
        for pos in (a, b): self.click(pos, 'mtr_dashboard')
        car = t.network.cars[1]
        require(car.path == (a, via, b), 'wrong route')
        self.click(counter); self.click(gate)
        require(gate not in s.cubes.collidable and t.network.tickets == 0, 'ticket / gate failed')
        self.click(display)
        require(s.gui.tooltip_text == '0:10', 'departure timer did not report remaining dwell')
        self.click(stop)
        require(not s.cubes.state_at(stop)['pressed_ticks'], 'empty hand powered operator button')
        self.click(stop,'mtr_creative_driver_key')
        require(s.cubes.state_at(stop)['pressed_ticks'] == 40, 'missing operator pulse')
        for _ in range(6): s.mod_loader.post('client_tick',scene=s,dt=.5)
        self.click(a)
        require(t.rider == 1, 'open-door boarding failed')

        seen_far_end = False; peak=0.; motion=set(); door_states=set()
        for frame in range(3600):
            self.advance(1/60)
            s.host.pump()
            s.updateScene(1/60)
            p.inventory.draw(); s.gui.update(); s.host.flip()
            peak=max(peak,car.speed); motion.add(car.motion); door_states.add(car.door_state[2])
            if frame == 580:
                require(car.travelled > 0 and math.dist(p.position, car.pose()[0]) < 2.1, 'passenger not moving with train')
            if car.index == 2 and car.doors_open and not seen_far_end:
                require(car.direction == -1, 'terminal reversal failed')
                seen_far_end = True
                key(ord('b'))
                require(t.rider is None, 'could not alight')
                # Watch the return trip from the side in the rendered world.
                p.is_spectator = True
                p.position = [12., 154., -7.]
                p.rotation = [10., -70.]
            if seen_far_end and car.direction == -1 and car.travelled > 3 and 'route_image' not in self.report:
                s.draw(0.)
                self.report['route_image'] = str(capture_back(s.host, 'transit_running.png'))
            if seen_far_end and car.index == 0 and car.direction == 1 and car.dwell:
                break
        else:
            raise AssertionError('train did not return to first station')
        require(gate in s.cubes.collidable, 'gate did not close')
        require(not t.view.failed and ('vehicle',stock,0) in t.view.batches,'world renderer did not draw the vehicle rig')
        require({'Accelerating','Braking','At platform'}<=motion and len(door_states)==4,'incomplete motion cycle')
        assert_no_gl_error('live round trip')
        self.report['route'] = dict(stock=stock, blocks_each_way=28, rendered_ticks=frame+1,
                                    simulated_seconds=(frame+1)/60, terminals=['A','B','A'],peak_kmh=peak*3.6,
                                    motion=sorted(motion),door_states=sorted(door_states))

    def train_animation(self):
        """Fixed camera, one uploaded car. Only the simulation's door clock changes."""
        from OpenGL import GL,GLU
        from PIL import Image
        from mods.mtr.network import Network
        from mods.mtr.view import placements
        from tests.headless import OUTPUT,assert_no_gl_error

        t=self.t; stock='london_underground_1992_refit_cab_forward'; net=Network()
        a,b=(0,64,0),(0,64,80);net.node(a,'A');net.node(b,'B');net.connect(a,b,'default_3d')
        car=net.cars[net.dispatch(a,b,stock,t.catalog.vehicles[stock].data)]
        w,h=480,176; bg=(16,25,34); GL.glViewport(0,0,w,h); GL.glUseProgram(0)
        GL.glMatrixMode(GL.GL_PROJECTION); GL.glLoadIdentity(); GL.glOrtho(-11,11,-11*h/w,11*h/w,.1,80)
        GL.glMatrixMode(GL.GL_MODELVIEW); GL.glLoadIdentity(); GLU.gluLookAt(24,67,2,0,66.1,0,0,1,0)
        GL.glEnable(GL.GL_DEPTH_TEST); GL.glDepthMask(True); GL.glDisable(GL.GL_CULL_FACE); GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_ALPHA_TEST);GL.glReadBuffer(GL.GL_BACK); GL.glPixelStorei(GL.GL_PACK_ALIGNMENT,1)
        GL.glClearColor(*(c/255 for c in bg),1.); key=('vehicle',stock,0)
        frames=[];elapsed=0.;batch=None
        try:
            for step in range(49):
                time_at_platform=step*.2;car.advance(time_at_platform-elapsed);elapsed=time_at_platform
                GL.glClear(GL.GL_COLOR_BUFFER_BIT|GL.GL_DEPTH_BUFFER_BIT)
                jobs=[j for j in placements(net,t.catalog,(24,67,2)) if j.key==key]; t.view.draw(t.catalog,jobs)
                current=t.view.batches.get(key);require(current is not None,'missing animated vehicle batch')
                if batch is None: batch=current
                require(current is batch,'door motion rebuilt the vehicle')
                raw=GL.glReadPixels(0,0,w,h,GL.GL_RGB,GL.GL_UNSIGNED_BYTE)
                frames.append(np.frombuffer(raw,np.uint8).reshape(h,w,3)[::-1].copy())
            require(np.any(frames[0]!=bg),'blank rolling stock frame')
            def changed(i,j):return int(np.any(frames[i]!=frames[j],axis=2).sum())
            # 1.4 and 1.8 s are both opening (same visibility conditions),
            # 8.0 and 8.4 s are both closing. Differences must be real travel.
            opening_pixels=changed(7,9);closing_pixels=changed(40,42)
            require(min(opening_pixels,closing_pixels)>15,'doors did not move through intermediate poses')
            require(changed(0,48)==0,'stationary car did not return to its closed pose')
            assert_no_gl_error('animated doors')
            path=OUTPUT/'mtr_train_doors.gif';images=[Image.fromarray(frame) for frame in frames]
            images[0].save(path,save_all=True,append_images=images[1:],duration=200,loop=0)
            self.report['train_animation']=dict(stock=stock,opening_pixels=opening_pixels,closing_pixels=closing_pixels,
                unique_poses=len({frame.tobytes() for frame in frames}),baked_groups=len(batch[0]),preview=str(path))
        finally:GL.glViewport(0,0,*self.s.host.size)

    def item_use(self):
        """Use non-placeable active items with their real, inventory-backed stacks."""
        from mods.envelope import runtime as mail

        s, p, bus = self.s, self.p, self.s.mod_loader
        inv = p.inventory.inventory
        def use_held():
            self.advance(.1)
            p.mouseEvent(3, 1/60)

        a, b = (-8, 177, 0), (4, 177, 0)
        self.place(a, mail.MAILBOX); self.place(b, mail.MAILBOX)
        self.click(b, mail.ADDRESS_TAG)
        tag = inv[0]
        require(bool(mail.mail_field(tag, 'address')), 'address tag did not bind')
        for kind in (mail.LETTER_AND_QUILL, mail.PACKAGE):
            stack = self.hold(kind)
            if kind == mail.LETTER_AND_QUILL:
                stack.append({'draft':'Platform seven'})
                inv[1] = tag
                sealed = mail.SEALED_LETTER
            else:
                inv[1] = ['glass_bottle', 3, {'note':'fragile'}]
                sealed = mail.SEALED_PACKAGE
            self.aim(b); use_held()
            require(inv[0][0] == sealed, f'{kind} did not seal')
            self.aim(a); use_held()
            require(inv[0] == ['',0], f'{kind} not dispatched')
            for _ in range(50):
                self.advance(.05)
                bus.post('client_tick', scene=s, dt=.05)
            self.click(b)
            require(inv[0][0] == sealed and mail.mail_field(inv[0], 'delivered'), 'mail retrieval failed')
            p.rotation = [-90.,0.]; use_held()
            if kind == mail.LETTER_AND_QUILL:
                require(inv[0][0] == mail.LETTER and s.gui.tooltip_text == 'Platform seven', 'letter text lost')
            else:
                require(inv[0] == ['glass_bottle',3,{'note':'fragile'}], 'package contents changed')

        food = bus.loaded_mods['appleskin']
        edible = sorted(set(food.FOODS).intersection(s.inventory_textures))
        for name in edible:
            n = food.state(p); n.food, n.saturation = 7, 0.
            expected = n.preview(name)
            self.hold(name); use_held()
            require((n.food,n.saturation) == expected and inv[0] == ['',0], f'{name}: consumption')

        drive = bus.loaded_mods['projectmach']
        self.hold(drive.ITEM_NAME); use_held()
        state = drive.get_state(p)
        require(state.equipped, 'drive did not equip')
        start = list(p.position)
        p.rotation = [0.,0.]
        s.host.keys_down.add(drive.KEY_W)
        try:
            for _ in range(120):
                self.advance(1/60); p.update(1/60)
        finally:
            s.host.keys_down.discard(drive.KEY_W)
        require(math.dist(p.position,start) > 1 and state.fuel < drive.FUEL_CAPACITY, 'drive did not fly')
        self.hold('coal_ore'); use_held()
        require(state.fuel == drive.FUEL_CAPACITY and inv[0] == ['',0], 'drive refuel failed')
        self.hold(drive.ITEM_NAME); use_held()
        require(not state.equipped, 'drive did not unequip')
        self.report['item_use'] = dict(mail=['letter','package'], foods=edible, mach_flight='equip, fly, refuel, unequip')

    def terrain(self):
        from OpenGL import GL
        from game.world import gen_worker

        s, gen = self.s, self.s.worldGen
        def settle():
            s.cubes.flush_generated_lighting()
            require(s.light.voxel_lighting.flush(timeout=30), 'lighting did not finish')
            s.cubes.rebuild_dirty_chunks((16,70,0), max_rebuilds=10000, cube_budget=100000, time_budget=0)
            require(not s.cubes._dirty_chunks, 'meshing did not finish')
            GL.glFinish()

        settle()
        gen._configure_fastgen()
        gen_worker.generate_chunk((4096,-4096))  # warm worker (not measured)
        volume, insert = [], []
        count = 0
        start = time.perf_counter()
        for x in range(16, 48, 4):
            for z in range(0, 16, 4):
                require((x,z) not in gen.generated_chunks, 'benchmark origin already generated')
                begin = time.perf_counter_ns()
                payload = gen_worker.generate_chunk((x,z))
                mid = time.perf_counter_ns()
                count += gen._ingest_payload(payload, defer_lighting=True)
                end = time.perf_counter_ns()
                volume.append((mid-begin)/1e6); insert.append((end-mid)/1e6)
        settle()
        total = (time.perf_counter()-start)*1000
        self.report['world_build_ms'] = dict(chunks=len(volume), blocks=count, backend=gen_worker.backend_name(),
                mean_volume=statistics.mean(volume), mean_install=statistics.mean(insert),
                batch_including_lighting_mesh_upload=total, amortized_ready=total/len(volume))


def audit_catalog(transit, host, report):
    """Use each material and its actual shader. A clear back buffer cannot pass."""
    from OpenGL import GL, GLU
    from game.entity.FBXMob import get_shared_fbx_renderer
    from tests.headless import assert_no_gl_error

    renderer = get_shared_fbx_renderer()
    passed, failures = Counter(), {}
    report['catalog_draws'], report['catalog_failures'] = passed, failures
    bg = (17, 7, 29)
    side = min(160, *host.size)
    GL.glViewport(0, 0, side, side)
    GL.glUseProgram(0)
    GL.glEnable(GL.GL_DEPTH_TEST); GL.glDepthMask(True)
    GL.glDisable(GL.GL_CULL_FACE); GL.glDisable(GL.GL_BLEND); GL.glDisable(GL.GL_ALPHA_TEST)
    GL.glClearColor(*(c/255 for c in bg), 1.)
    GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1); GL.glReadBuffer(GL.GL_BACK)
    groups = [('rail', transit.catalog.rails, (8,)), ('sign', transit.catalog.signs, (1,)),
              ('object', transit.catalog.objects, (1,)), ('vehicle', transit.catalog.vehicles, (0,1))]
    for kind, entries, states in groups:
        for ident in entries:
            host.pump()
            for state in states:
                key = kind,ident,state
                uploaded = None
                try:
                    parts = transit.view.parts(transit.catalog, key)
                    lo = np.min([m.vertices.min(axis=0) for m,_ in parts], axis=0)
                    hi = np.max([m.vertices.max(axis=0) for m,_ in parts], axis=0)
                    center = (hi+lo)/2
                    radius = max(.01, np.linalg.norm(hi-lo)*.55)
                    uploaded = transit.view.upload(renderer, parts)
                    GL.glMatrixMode(GL.GL_PROJECTION); GL.glLoadIdentity()
                    GL.glOrtho(-radius, radius, -radius, radius, radius*.1, radius*10)
                    for direction in ((1.8,.85,1.3),(-1.5,-1.,-2.)):
                        GL.glMatrixMode(GL.GL_MODELVIEW); GL.glLoadIdentity()
                        eye = center + np.asarray(direction)*radius
                        GLU.gluLookAt(*eye, *center, 0,1,0)
                        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
                        with renderer.placements() as draw:
                            draw(uploaded[0], 0,0,0)
                        pixels = np.frombuffer(GL.glReadPixels(0,0,side,side,GL.GL_RGB,GL.GL_UNSIGNED_BYTE), np.uint8)
                        if np.any(np.abs(pixels.reshape(-1,3).astype(int)-bg) > 2):
                            break
                    else:
                        raise AssertionError('no changed framebuffer pixels from either side')
                    assert_no_gl_error(str(key))
                    passed[kind] += 1
                except Exception as exc:
                    failures['/'.join(map(str,key))] = repr(exc)
                finally:
                    if uploaded is not None: transit.view.release(uploaded)
    GL.glViewport(0,0,*host.size)
    require(not failures, f'{len(failures)} catalog draws failed: {list(failures.items())[:5]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-visible', action='store_true', help='show a window only if the hidden context fails')
    stages = ('terrain','blocks','inventory','item_use','route','train_animation','catalog','models_recipes','dependency_mods')
    parser.add_argument('--stages', nargs='+', choices=stages, default=stages)
    args = parser.parse_args()
    os.environ['PYGLET_HEADLESS'] = 'false'  # native desktop rendering, window initially invisible
    from tests import headless
    from tests.world_harness import create_world, close_world
    from game.Mod.forge.mod_manager import ModManager
    from OpenGL import GL

    suffix = '' if tuple(args.stages) == stages else '_' + '_'.join(args.stages)
    output = headless.OUTPUT/f'added_content_gl{suffix}.json'
    report = {'errors': {}}
    try:
        with ExitStack() as stack:
            host = open_host(stack, args.allow_visible)
            report.update(visible=host.window.visible, gpu=GL.glGetString(GL.GL_RENDERER).decode())
            scene = create_world(host, seed=7331, chunks=9)
            stack.callback(close_world, scene)
            base_icons = set(scene.inventory_textures)
            tmp = Path(stack.enter_context(TemporaryDirectory()))
            sim = [0.]
            manager = ModManager(gl=scene, mods_path='mods', config_path=tmp/'prefs.json',
                                 data_path=tmp/'data', clock=lambda:time.perf_counter()+sim[0])
            stack.callback(manager.close)
            scene.mod_manager, scene.mod_loader = manager, manager.loader
            report['mods'] = sorted(manager.load_all())
            require(not manager.loader.failed_mods, str(manager.loader.failed_mods))
            def advance(dt):
                sim[0] += dt
                manager.update(dt)
            r = Replay(scene, manager, advance, report)
            for stage in args.stages:
                try:
                    if stage == 'catalog': audit_catalog(r.t,host,report)
                    elif stage == 'inventory': r.inventory(set(scene.inventory_textures)-base_icons)
                    else: getattr(r,stage)()
                    headless.assert_no_gl_error(stage)
                    print(f'PASS {stage}', flush=True)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    report['errors'][stage] = repr(exc)
            require(not manager.event_errors, f'mod callback errors: {manager.event_errors}')
    except Exception as exc:
        report['errors']['session'] = repr(exc)
        raise
    finally:
        report['audio_module_loaded'] = 'pyglet.media' in sys.modules
        output.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
        print(f'Report: {output}')
    return int(bool(report['errors']) or report['audio_module_loaded'])


if __name__ == '__main__':
    raise SystemExit(main())
