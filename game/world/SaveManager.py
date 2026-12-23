"""Versioned, atomic world persistence shared by the launcher and tests."""

from copy import deepcopy
from itertools import islice

from game.world.checkpoint_io import VERSION as SAVE_VERSION, read_world, section_entries, write_world
from game.world.WorldLibrary import SAVE_FILENAME

def _native_mobs(scene):
    for mob in getattr(scene,'entity',()):
        kind=type(mob).__dict__.get('SAVE_KIND')  # mods own their entities via world_save
        if kind and not mob.is_dead:
            record={'kind':kind,'position':list(mob.position),'rotation':list(mob.rotation),'hp':mob.hp,'dy':mob.dy}
            if kind=='sheep': record.update(sheared=mob.sheared,wool_color=mob.wool_color)
            yield record


def capture_world(world_gen, scene):
    """Freeze one simulation instant on the game thread. The writer never touches a live cube, mod or GL context."""
    finish_partial = getattr(world_gen, 'finish_partial_chunk', None)
    if finish_partial is not None:
        finish_partial()
    cubes = scene.cubes
    player = scene.player
    inventory = player.inventory
    # Keep data belonging to disabled optional content. Re-saving a world
    # without MTR must not silently erase its network and service positions.
    mod_state = dict(getattr(world_gen, '_saved_mod_state', {}))
    mod_loader = getattr(scene, "mod_loader", None)
    if mod_loader is not None:
        results = mod_loader.post(
            "world_save", scene=scene, include_owners=True,
        )
        for mod_id, state in results:
            if mod_id and state is not None:
                mod_state[mod_id] = state
    pool=getattr(getattr(scene,'droppedBlock',None),'pool',None)
    drops=[(tuple(d.position),d.name,d.count,d.metadata,tuple(d.velocity),d.pickup_delay,d.render_all)
           for d in pool.blocks.values()] if isinstance(getattr(pool,'blocks',None),dict) else []
    pending=list(getattr(inventory,'pending_returns',()))
    owner=getattr(getattr(scene,'active_modal',None),'slot_owner',None)
    if getattr(owner,'temporary_inputs',False) is True:
        pending.extend(owner.grid[i] for i in owner.GRID_SLOTS if owner.grid[i][1])
    spawn=getattr(scene,'startPlayerPos',None)
    if not spawn or spawn==[0,-9000,0]: spawn=player.position
    data = {
        "version": SAVE_VERSION,
        "mod_state": mod_state,
        "seed": world_gen.seed,
        'spawn_position':list(spawn), 'drops':drops, 'mobs':list(_native_mobs(scene)),
        "block_states": {
            position: dict(state) for position, state in cubes.block_states.items()
            if state
        },
        "fluids": {
            position: (state.level, state.source, state.falling)
            for position, state in cubes.fluids.items()
            if not state.source or state.level or state.falling
        },
        "generated_chunks": sorted(world_gen.generated_chunks),
        "player": {
            "position": list(player.position),
            "rotation": list(player.rotation),
            "hp": player.hp,
            'dead':player.playerDead, 'spectator':player.is_spectator, 'camera':player.cameraType,
            'velocity':(player.velocity_x,player.dy,player.velocity_z),'fall':player.fall_distance,
            'cursor':inventory.draggingItem,'pending_returns':pending,
            "active_slot": inventory.activeInventory,
            "inventory": {
                slot: list(stack) for slot, stack in inventory.inventory.items() if slot!=inventory.RESULT_SLOT
            },
            "durability": dict(inventory.durability),
        },
    }
    cycle=getattr(scene,'dayNight',None)
    if cycle is not None: data['environment']=(cycle.total_ticks,cycle.weather_strength)
    if hasattr(cubes,'fluid_queue'):
        data['simulation']={'water_queue':tuple(cubes.fluid_queue),'water_time':cubes.fluid_accumulator,
                            'redstone_time':cubes.redstone_accumulator,'redstone_tick':cubes.redstone.tick_count,
                            'pending_gates':dict(cubes.redstone._pending_gates),'block_updates':cubes.block_updates.snapshot()}
    data=deepcopy(data)  # stack metadata, mod dictionaries and block states can change next frame
    if hasattr(cubes,'render_chunks'):
        data.update(section_size=cubes.RENDER_CHUNK_SIZE,block_count=len(cubes.cubes),
                    sections={key:c.freeze_blocks() for key,c in cubes.render_chunks.items() if c.cubes})
    else: data['blocks']={p:c.name for p,c in cubes.cubes.items()}
    return data


def save_world(save_path, world_gen, scene, name=None):
    data=capture_world(world_gen,scene)
    path=write_world(save_path,data,name,getattr(world_gen,'_used_backup',False))
    world_gen._saved_mod_state=data['mod_state']; world_gen._used_backup=False
    return path


class WorldRestore:
    """Incrementally restore a save while the loading screen keeps drawing."""

    def __init__(self, scene, data):
        from game.world.worldGenerator import worldGenerator

        self.scene = scene
        self.data = data
        seed = data.get("seed")
        if seed is None:
            seed = getattr(scene.worldGen, "seed", 43242)
        self.world_gen = worldGenerator(scene, seed)
        self.world_gen._saved_mod_state = dict(data.get('mod_state', {}))
        self.world_gen._used_backup = bool(data.get('_used_backup'))
        scene.worldGen = self.world_gen

        generated = {
            tuple(origin) for origin in data.get("generated_chunks", ())
            if isinstance(origin, (tuple, list)) and len(origin) == 2
        }
        self.world_gen.generated_chunks = generated
        if data.get('version')==1 and 'generated_chunks' not in data:
            from settings import CHUNK_SIZE
            sx,_,sz=CHUNK_SIZE
            generated.update((x//sx*sx,z//sz*sz) for x,_,z in data['blocks'])
        self.world_gen.queued_chunks.difference_update(generated)
        self.world_gen.queue = type(self.world_gen.queue)(
            origin for origin in self.world_gen.queue if origin not in generated
        )

        self.fluid_data = data.get("fluids", {})
        self.block_states = data.get("block_states", {})
        if not isinstance(self.block_states, dict):
            raise ValueError("World save has invalid block state")
        if 'sections' in data:
            self._entries=section_entries(data['sections'],data['section_size'])
            self.total_blocks=data['block_count']
        else:
            self._entries=iter(data['blocks'].items())
            self.total_blocks=len(data['blocks'])
        self.loaded_blocks = 0
        self._blocks_finished = False
        self.complete = False

    @property
    def progress(self):
        if self.complete:
            return 1.0
        if not self.total_blocks:
            return 0.0
        return min(1.0, self.loaded_blocks / self.total_blocks)

    def step(self, block_budget=2048, lighting_budget=2):
        """Insert a bounded block/light batch and return whether restore is done."""
        if self.complete:
            return True
        cubes = self.scene.cubes
        if not self._blocks_finished:
            if block_budget is None:
                batch = self._entries
                count = self.total_blocks - self.loaded_blocks
            else:
                batch = list(islice(self._entries, max(1, int(block_budget))))
                count = len(batch)
            if count:
                cubes.add_generated_blocks(
                    batch, fluid_data=self.fluid_data,
                    block_states=self.block_states, defer_lighting=True,
                )
                self.loaded_blocks += count
                if block_budget is not None:
                    return False
            self._blocks_finished = True

        if cubes._pending_lighting_sections:
            cubes.flush_generated_lighting(max_sections=lighting_budget)
            if cubes._pending_lighting_sections:
                return False
        self._finish()
        return True

    def _finish(self):
        # Revalidate only non-source flow. Natural/source water stays dormant
        # until a neighbouring edit, while edited flow settles normally.
        cubes=self.scene.cubes
        if 'simulation' in self.data:
            sim=self.data['simulation']; cubes.fluid_queue.clear(); cubes.fluid_pending.clear()
            for position in sim['water_queue']: cubes._schedule_fluid(position)
            cubes.fluid_accumulator=sim['water_time']; cubes.redstone_accumulator=sim['redstone_time']
            cubes.redstone.tick_count=sim['redstone_tick']; cubes.redstone._pending_gates=dict(sim['pending_gates'])
            cubes.block_updates.restore(sim['block_updates'])
        else:
            for position, state in cubes.fluids.items():
                if not state.source: cubes._schedule_fluid(position)

        player_data = self.data.get("player")
        if player_data:
            player = self.scene.player
            position=player_data.get('position',(0,-90,0)); spawn=self.data.get('spawn_position',position)
            dead=player_data.get('dead',False)
            if dead: position=self.world_gen.find_safe_spawn(round(spawn[0]),round(spawn[2])) or spawn
            player.reset_for_world(position)
            player.rotation = list(player_data.get("rotation", (0, 0)))
            player.hp = 20 if dead else max(1,player_data.get('hp',20))
            player.is_spectator=not dead and bool(player_data.get('spectator',False))
            camera=player_data.get('camera',1); player.cameraType=camera if camera in (1,2,3) else 1
            if not dead:
                player.velocity_x,player.dy,player.velocity_z=player_data.get('velocity',(0.,0.,0.))
                player.fall_distance=player_data.get('fall',0.)
            inventory = player.inventory
            for slot in inventory.inventory:
                inventory.inventory[slot] = ["", 0]
            inventory.draggingItem = deepcopy(player_data.get('cursor',[]))
            inventory.activeInventory = max(0, min(8, int(player_data.get("active_slot", 0))))
            for slot, stack in player_data.get("inventory", {}).items():
                if slot in inventory.inventory and slot!=inventory.RESULT_SLOT:
                    restored = [stack[0], int(stack[1])]
                    if len(stack) > 2:
                        restored.append(stack[2])
                    inventory.inventory[slot] = restored
            inventory.durability = {
                slot: int(value) for slot, value in player_data.get("durability", {}).items()
            }
            inventory.pending_returns=deepcopy(player_data.get('pending_returns',[]))
            if inventory.pending_returns: inventory.reclaim_items()
            self.scene.startPlayerPos = list(spawn)
            player.lastPlayerPosOnGround = list(player.position)
        cycle=getattr(self.scene,'dayNight',None)
        if cycle is not None and 'environment' in self.data:
            cycle.total_ticks,weather=self.data['environment']; cycle.update(0); cycle.set_weather(weather)
            # Let the weather system adopt the restored intensity (held stable
            # until its cycle next changes) instead of snapping back to clear.
            system=getattr(self.scene,'weather',None)
            if system is not None and hasattr(system,'sync_from'):
                system.sync_from(cycle)
        dropped=getattr(self.scene,'droppedBlock',None)
        if dropped is not None and 'drops' in self.data:
            if isinstance(getattr(getattr(dropped,'pool',None),'blocks',None),dict): dropped.clear()
            for pos,item,count,meta,vel,delay,visible in self.data['drops']:
                dropped.addBlock(pos,item,count=count,metadata=meta,velocity=vel,pickup_delay=delay,dr=visible)
        if self.data.get('mobs'):
            factories=self.scene.entity_types()
            for record in self.data['mobs']:
                kind=record['kind']
                if kind not in ('cow','sheep','sparrow','zombie'): continue
                mob=factories[kind](self.scene)
                mob.position=list(record['position']); mob.rotation=list(record['rotation']); mob.hp=record['hp']; mob.dy=record['dy']
                if kind=='sheep': mob.wool_color=record['wool_color']; mob.sheared=record['sheared']
                self.scene._register_entity(mob)
        mod_loader = getattr(self.scene, "mod_loader", None)
        if mod_loader is not None:
            mod_loader.post(
                "world_load", scene=self.scene,
                data=self.data.get("mod_state", {}), data_by_owner=True,
            )
        self.complete = True


def restore_world(scene, data):
    """Synchronously restore a save using the incremental restore machinery."""
    task = WorldRestore(scene, data)
    task.step(block_budget=None, lighting_budget=None)
    return task.world_gen
