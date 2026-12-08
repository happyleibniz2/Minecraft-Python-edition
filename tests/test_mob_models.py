"""Model-space regression tests that do not require an OpenGL context."""

import unittest

from game.entity.Cow import Cow
from game.entity.Sheep import Sheep
from game.entity.Sparrow import Sparrow
from game.entity.Zombie import Zombie


class MobModelTests(unittest.TestCase):
    def test_passive_mob_feet_align_with_entity_ground(self):
        for model in (Cow, Sheep, Sparrow):
            with self.subTest(model=model.__name__):
                root_to_feet = model.GROUND_OFFSET - 24 * model.MODEL_SCALE
                self.assertAlmostEqual(root_to_feet, -1.25)

    def test_zombie_feet_align_instead_of_floating(self):
        root_to_feet = Zombie.GROUND_OFFSET - 24 * Zombie.MODEL_SCALE
        self.assertAlmostEqual(root_to_feet, -1.25)

    def test_vanilla_cow_and_sheep_part_dimensions(self):
        self.assertEqual(Cow.BODY[:6], (-6, -10, -7, 12, 18, 10))
        self.assertEqual(Cow.HEAD[:6], (-4, -4, -6, 8, 8, 6))
        self.assertEqual(Sheep.BODY[:6], (-4, -10, -7, 8, 16, 6))
        # SheepFurModel does not inflate its head; only its body and legs grow.
        self.assertEqual(Sheep.FUR_HEAD[:6], (-3, -4, -4, 6, 6, 6))
        self.assertEqual(Sheep.FUR_BODY[:6], (-5.75, -11.75, -8.75, 11.5, 19.5, 9.5))


if __name__ == "__main__":
    unittest.main()
