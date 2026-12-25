import math
import os

# Must run before pyglet.gl is imported: pyglet 2.x otherwise creates a hidden
# 1x1 shadow window and a second GL context, and the game must own exactly one
# window/context.
import pyglet
pyglet.options['shadow_window'] = False
from OpenGL.GL import *

from game.Items import can_harvest, is_tool, mining_speed, parse_tool
from game.texture_utils import get_mipmapped_texture

class DestroyBlock:
    BLOCK_HARDNESS = {
        "grass": 0.6,
        "dirt": 0.5,
        "gravel": 0.6,
        "sand": 0.5,
        "sandstone": 0.8,
        "stone": 1.5,
        "cobblestone": 2.0,
        "brick": 2.0,
        "glass": 0.3,
        "glowstone": 0.3,
        "lamp": 0.3,
        "wire": 0.0,
        "lever": 0.2,
        "button": 0.2,
        "logic_and": 0.5,
        "logic_or": 0.5,
        "logic_xor": 0.5,
        "logic_not": 0.5,
        "door": 1.0,
        "piston": 1.5,
        "piston_head": None,
        "chest": 1.0,
        "spawner": None,
        "obsidian": 20.0,
        "netherrack": 0.5,
        "cobblestone_mossy": 2.0,
        "stone_bricks": 1.5,
        # Stone family (vanilla hardness); ores fall back to the 3.0 rule.
        "andesite": 1.5, "diorite": 1.5, "granite": 1.5,
        "polished_andesite": 1.5, "polished_diorite": 1.5, "polished_granite": 1.5,
        "deepslate": 3.0, "cobbled_deepslate": 3.0, "polished_deepslate": 3.0,
        "deepslate_bricks": 1.5, "tuff": 1.5, "polished_tuff": 1.5,
        "calcite": 0.75,
        "oak_door": 3.0,
        "iron_block": 5.0,
        "planks_oak": 2.0,
        "crafting_table": 2.5,
        "cactus": 0.4,
        "sapling": 0.0,
        "tnt": 0.0,
        "torch": 0.0,
        "tall_grass": 0.0,
        "ancient_debris": 30.0,
        "bone_block": 2.0,
        "cow": 0.5,
        "clouds": 0.2,
        "nocolor": 1.0,
        "bedrock": None,
        "water": None,
        "lava": None,
        "debug": 1.0,
    }
    TOOL_REQUIRED = {
        "stone", "cobblestone", "brick", "sandstone", "glowstone",
        "iron_block", "bone_block", "ancient_debris",
    }

    def __init__(self, gl):
        self.gl = gl
        self.destroyStage = -1
        self.textures = {}
        self.destroyPos = [0, 0, 0]
        self.loadTextures()

    def loadTextures(self):
        print("Loading block destroy textures...")
        for e, i in enumerate(sorted(os.listdir("textures/blocks/block_destroy"))):
            texture = get_mipmapped_texture(pyglet.image.load(
                "textures/blocks/block_destroy/" + i
            ))
            self.textures[e] = pyglet.graphics.TextureGroup(texture)
            glBindTexture(texture.target, texture.id)
            glTexParameteri(texture.target, GL_TEXTURE_MAG_FILTER, GL_NEAREST)

    def drawDestroy(self, ox, oy, oz):
        if self.destroyStage == -1:
            return

        s = 1.01
        x, y, z = ox + s / 2, oy + s / 2, oz + s / 2
        X, Y, Z = x - s, y - s, z - s

        vertexes = [
            (X, y, z, x, y, z, x, Y, z, X, Y, z),
            (x, y, Z, X, y, Z, X, Y, Z, x, Y, Z),
            (x, y, z, x, y, Z, x, Y, Z, x, Y, z),
            (X, y, Z, X, y, z, X, Y, z, X, Y, Z),
            (x, y, z, X, y, z, X, y, Z, x, y, Z),
            (x, Y, Z, X, Y, Z, X, Y, z, x, Y, z),
        ]

        tex_coords = ('t2f', (0, 0, 1, 0, 1, 1, 0, 1))
        mode = GL_QUADS
        stg = int(self.destroyStage)
        self.gl.stuffBatch.add(4, mode, self.textures[stg], ('v3f', vertexes[0]), tex_coords)
        self.gl.stuffBatch.add(4, mode, self.textures[stg], ('v3f', vertexes[1]), tex_coords)
        self.gl.stuffBatch.add(4, mode, self.textures[stg], ('v3f', vertexes[2]), tex_coords)
        self.gl.stuffBatch.add(4, mode, self.textures[stg], ('v3f', vertexes[3]), tex_coords)
        self.gl.stuffBatch.add(4, mode, self.textures[stg], ('v3f', vertexes[4]), tex_coords)
        self.gl.stuffBatch.add(4, mode, self.textures[stg], ('v3f', vertexes[5]), tex_coords)

    def destroy(self, blockName, blockByVec, dt):
        if self.destroyStage == -1 or blockByVec[0] != self.destroyPos:
            self.destroyStage = 0
            self.destroyPos = blockByVec[0]

        held = self._held_item()
        break_time = self.get_break_time(blockName, held)
        if break_time is None:
            self.destroyStage = -1
            return

        if break_time == 0:
            self.destroyStage = 10
        else:
            self.destroyStage += dt * 10 / break_time

        if self.destroyStage >= 10 - 1e-9:
            self.destroyStage = -1
            cube = self.gl.cubes.cubes.get(blockByVec[0])
            if cube is None:
                return

            # Minecraft only drops the block when the right tool was used
            if can_harvest(held, cube.name) and cube.name != "tall_grass":
                if cube.name == "leaves_oak":
                    self.gl.droppedBlock.addBlock(blockByVec[0], "sapling")
                else:
                    self.gl.droppedBlock.addBlock(blockByVec[0], cube.name)

            self._damage_tool(held)
            self.gl.blockSound.playBlockSound(cube.name, position=cube.p)
            self.gl.particles.addParticle(cube.p, cube, direction="down")
            self.gl.cubes.remove(blockByVec[0])

    def _held_item(self):
        """Name of the item in the player's selected hotbar slot."""
        player = getattr(self.gl, "player", None)
        inventory = getattr(player, "inventory", None)
        if inventory is None:
            return ""
        stack = inventory.inventory.get(inventory.activeInventory, ["", 0])
        return stack[0] if stack[1] else ""

    def _damage_tool(self, held):
        """Spend one durability point, breaking the tool when exhausted."""
        if not is_tool(held):
            return
        player = getattr(self.gl, "player", None)
        inventory = getattr(player, "inventory", None)
        if inventory is None:
            return
        parsed = parse_tool(held)
        amount = 2 if parsed is not None and parsed[1] == "sword" else 1
        inventory.damage_tool(inventory.activeInventory, amount)

    @classmethod
    def get_break_time(cls, block_name, held=""):
        """Break time in seconds, following Minecraft's formula.

        ``damage = speed / hardness``, divided by 30 when the block can be
        harvested and by 100 when it cannot, then rounded up to whole ticks.
        """
        if block_name.endswith("_ore"):
            hardness = 3.0
        elif block_name.endswith("_wool"):
            hardness = 0.8
        elif block_name.startswith("log_"):
            hardness = 2.0
        elif block_name.startswith("leaves_"):
            hardness = 0.2
        else:
            hardness = cls.BLOCK_HARDNESS.get(block_name, 1.0)

        if hardness is None:
            return None
        if hardness == 0:
            return 0

        speed = mining_speed(held, block_name)
        harvestable = can_harvest(held, block_name)
        divisor = 30 if harvestable else 100

        ticks = math.ceil(hardness * divisor / speed)
        return max(1, ticks) / 20
