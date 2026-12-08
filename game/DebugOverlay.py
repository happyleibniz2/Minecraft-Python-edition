"""F3 debug HUD state, formatting and rendering.

This module deliberately has no window, GL or audio imports so the overlay can
be tested in the zero-window headless suite.
"""

import math

from game.world.Biomes import getBiomeByTemp


class DebugOverlay:
    """A toggleable Minecraft-style information overlay."""

    def __init__(self, version):
        self.version = str(version)
        self.visible = False

    def toggle(self):
        self.visible = not self.visible
        return self.visible

    @staticmethod
    def _block_position(position):
        # Blocks are centered on integer coordinates in this engine.
        return tuple(math.floor(float(value) + 0.5) for value in position)

    @staticmethod
    def _facing(yaw):
        directions = ("north", "east", "south", "west")
        return directions[int(math.floor((yaw % 360.0) / 90.0 + 0.5)) % 4]

    def lines(self, scene, fps):
        player = scene.player
        position = player.position
        block = self._block_position(position)
        chunk = tuple(value // 16 for value in block)
        pitch, yaw = player.rotation
        world = scene.worldGen
        biome = getBiomeByTemp(world.perlinBiomes(position[0], position[2]) * 3)
        return (
            f"Minecraft {self.version}",
            f"{float(fps):.1f} fps",
            f"XYZ: {position[0]:.3f} / {position[1]:.5f} / {position[2]:.3f}",
            f"Block: {block[0]} / {block[1]} / {block[2]}",
            f"Chunk: {chunk[0]} / {chunk[1]} / {chunk[2]}",
            f"Facing: {self._facing(yaw)} (yaw={yaw:.1f}, pitch={pitch:.1f})",
            f"Biome: {biome}",
            f"Looking at: {scene.lookingAt}",
            f"Loaded chunks: {world.generated_count}",
            f"Entities: {len(scene.entity)}",
        )

    def draw(self, scene, fps):
        """Queue the overlay in the native UI batch; return whether it drew."""
        if not self.visible:
            return False
        renderer = scene.gui.renderer
        for index, line in enumerate(self.lines(scene, fps)):
            renderer.text(
                line, 8, scene.HEIGHT - 8 - index * 18,
                size=12, color=(224, 224, 224), anchor_y="top",
                shadow=True, layer=80,
            )
        return True
