"""Data-driven wildlife definitions for the Python Naturalist adaptation.

The 47 ids mirror the wildlife ``entity.naturalist.*`` entries in Naturalist
2.0.7.  Rendering and AI consume these records; registration never contains a
second hand-maintained species list.
"""

from dataclasses import dataclass, field


GROUNDED = "grounded"
FLYING = "flying"
AQUATIC = "aquatic"


@dataclass(frozen=True)
class SpeciesDef:
    entity_id: str
    display_name: str
    movement: str
    hp: float
    width: float
    height: float
    speed: float
    primary: int
    secondary: int
    model: str = "quadruped"
    biomes: tuple = field(default_factory=tuple)
    spawn_weight: int = 0
    spawn_cap: int = 4
    group_size: tuple = (1, 1)
    temperament: str = "passive"  # passive, flee, or neutral
    traits: tuple = field(default_factory=tuple)
    variants: tuple = ("default",)
    capturable: bool = True
    loot: tuple = field(default_factory=tuple)  # (item, minimum, maximum, chance)
    texture: str = ""
    egg_item: str = ""
    egg_interval: float = 90.0
    attack_damage: float = 2.0


def _s(entity_id, name, movement, hp, width, height, speed, primary, secondary,
       **kwargs):
    return SpeciesDef(
        entity_id, name, movement, hp, width, height, speed, primary, secondary,
        **kwargs,
    )


_TEMPERATE = ("forest", "plains")
_COLD = ("taiga", "mountains", "big_mountains")
_HOT = ("desert", "plains")
_WATER = ("ocean",)
_COAST = ("ocean", "plains", "forest")


# Keep this table explicit: it doubles as readable, easily tunable adaptation
# data and avoids runtime inspection of the original Java archive.
DEFINITIONS = (
    _s("alligator", "Alligator", GROUNDED, 30, 1.35, 0.85, 0.75, 0x557047, 0xA2A66D,
       model="reptile", biomes=_COAST, spawn_weight=5, spawn_cap=2,
       temperament="neutral", traits=("egg", "amphibious"), variants=("green",),
       capturable=False, loot=(("hide", 0, 1, 0.65),), texture="alligator.png",
       egg_item="alligator_egg", egg_interval=150.0, attack_damage=4.0),
    _s("anglerfish", "Anglerfish", AQUATIC, 8, 0.75, 0.65, 0.8, 0x3C302E, 0xD8E66E,
       model="fish", biomes=_WATER, spawn_weight=3, spawn_cap=3, traits=("glow",),
       variants=("glow", "red"), loot=(("anglerfish", 1, 1, 1.0),), texture="anglerfish.png"),
    _s("ant", "Ant", GROUNDED, 2, 0.35, 0.25, 0.55, 0x6B321E, 0x241510,
       model="insect", biomes=_TEMPERATE + ("desert",), spawn_weight=10, spawn_cap=8,
       group_size=(2, 4), loot=(("ant", 0, 1, 0.25),)),
    _s("bass", "Bass", AQUATIC, 5, 0.7, 0.45, 1.15, 0x65714B, 0xC3B98A,
       model="fish", biomes=_WATER, spawn_weight=12, spawn_cap=7, group_size=(2, 4),
       traits=("school",), variants=("small", "medium", "large"),
       loot=(("bass", 1, 1, 1.0),), texture="bass.png"),
    _s("bear", "Brown Bear", GROUNDED, 30, 1.35, 1.4, 0.85, 0x5B3B27, 0x2A1B14,
       biomes=("forest", "taiga"), spawn_weight=4, spawn_cap=2, temperament="neutral",
       traits=("sleep",), capturable=False, loot=(("fur", 1, 2, 1.0),),
       texture="bear.png", attack_damage=4.0),
    _s("bird", "Bird", FLYING, 4, 0.5, 0.55, 1.65, 0x5680A8, 0xE8D8B4,
       model="bird", biomes=_TEMPERATE + ("taiga",), spawn_weight=13, spawn_cap=6,
       group_size=(1, 3), temperament="flee",
       variants=("blue_jay", "american_robin", "northern_cardinal"),
       loot=(("feather", 0, 1, 0.8),), texture="bird.png"),
    _s("black_bear", "Black Bear", GROUNDED, 28, 1.25, 1.35, 0.9, 0x242424, 0x66584D,
       biomes=("forest", "taiga", "mountains"), spawn_weight=4, spawn_cap=2,
       temperament="neutral", traits=("sleep",), capturable=False,
       loot=(("fur", 1, 2, 1.0),), attack_damage=4.0),
    _s("blobfish", "Blobfish", AQUATIC, 5, 0.65, 0.45, 0.5, 0xD99A9E, 0xF1C1BC,
       model="fish", biomes=_WATER, spawn_weight=3, spawn_cap=3,
       variants=("pink", "gray"), loot=(("blobfish", 1, 1, 1.0),)),
    _s("boar", "Boar", GROUNDED, 16, 1.0, 0.95, 1.0, 0x66503D, 0xD8C6A3,
       biomes=("forest", "plains", "taiga"), spawn_weight=7, spawn_cap=4,
       temperament="neutral", capturable=False, loot=(("bushmeat", 1, 2, 1.0),),
       attack_damage=3.0),
    _s("butterfly", "Butterfly", FLYING, 2, 0.45, 0.35, 0.85, 0xD98532, 0x252019,
       model="insect", biomes=("forest", "plains"), spawn_weight=14, spawn_cap=7,
       group_size=(1, 3), temperament="flee", traits=("pollinate",),
       variants=("monarch", "blue_morpho", "clouded_yellow", "red_admiral"),
       texture="butterfly.png"),
    _s("capybara", "Capybara", GROUNDED, 14, 1.05, 0.9, 0.65, 0x9B7652, 0x5C4533,
       biomes=("forest", "plains"), spawn_weight=6, spawn_cap=4, group_size=(1, 3),
       temperament="flee", traits=("sleep", "amphibious"), capturable=False,
       loot=(("hide", 0, 1, 0.5),)),
    _s("caterpillar", "Caterpillar", GROUNDED, 2, 0.4, 0.25, 0.25, 0x77A744, 0xD7D27A,
       model="caterpillar", biomes=("forest", "plains"), spawn_weight=9, spawn_cap=5,
       temperament="flee"),
    _s("catfish", "Catfish", AQUATIC, 8, 0.9, 0.5, 0.85, 0x565650, 0xB0A58E,
       model="fish", biomes=_WATER, spawn_weight=7, spawn_cap=4,
       loot=(("catfish", 1, 1, 1.0),)),
    _s("clam", "Clam", AQUATIC, 5, 0.55, 0.35, 0.08, 0xA9957E, 0xE5D4B8,
       model="clam", biomes=_WATER, spawn_weight=7, spawn_cap=4, traits=("hide", "stationary"),
       variants=("brown", "white"), loot=(("clam_meat", 1, 1, 1.0),)),
    _s("crab", "Crab", GROUNDED, 6, 0.7, 0.4, 0.55, 0xB94D37, 0xE7B56C,
       model="crab", biomes=_COAST, spawn_weight=8, spawn_cap=5, group_size=(1, 3),
       temperament="neutral", variants=("red", "blue", "orange", "brown", "yellow"),
       loot=(("crab_meat", 1, 1, 0.9),), attack_damage=1.0),
    _s("deer", "Deer", GROUNDED, 14, 0.95, 1.45, 1.35, 0x9B7048, 0xE2C79D,
       biomes=("forest", "plains", "taiga"), spawn_weight=10, spawn_cap=5,
       group_size=(1, 3), temperament="flee", variants=("default", "reindeer", "white"),
       capturable=False, loot=(("venison", 1, 2, 1.0), ("antler", 0, 1, 0.5)),
       texture="deer.png"),
    _s("desert_scorpion", "Desert Scorpion", GROUNDED, 8, 0.7, 0.4, 0.65, 0xC28A42, 0x3D2D20,
       model="scorpion", biomes=("desert",), spawn_weight=6, spawn_cap=3,
       temperament="neutral", traits=("hide",), loot=(("scorpion_poison_gland", 0, 1, 0.5),),
       attack_damage=2.0),
    _s("dragonfly", "Dragonfly", FLYING, 3, 0.5, 0.3, 1.8, 0x3B91A4, 0xA7D3CF,
       model="insect", biomes=_TEMPERATE, spawn_weight=10, spawn_cap=5,
       temperament="flee", variants=("blue", "green", "red")),
    _s("duck", "Duck", GROUNDED, 6, 0.65, 0.75, 0.85, 0x6D7350, 0xE2C45D,
       model="bird", biomes=_COAST, spawn_weight=10, spawn_cap=5, group_size=(1, 3),
       temperament="flee", traits=("egg", "amphibious"),
       loot=(("duck", 1, 1, 1.0), ("feather", 0, 2, 0.8)), texture="duck.png",
       egg_item="duck_egg", egg_interval=75.0),
    _s("elephant", "Elephant", GROUNDED, 50, 2.2, 2.65, 0.7, 0x898985, 0xB5B0A6,
       biomes=("plains", "desert"), spawn_weight=3, spawn_cap=3, group_size=(1, 3),
       temperament="neutral", capturable=False, loot=(("hide", 1, 2, 0.8),),
       texture="elephant.png", attack_damage=6.0),
    _s("firefly", "Firefly", FLYING, 2, 0.35, 0.3, 0.75, 0x41432B, 0xE5ED72,
       model="insect", biomes=("forest", "plains", "taiga"), spawn_weight=12,
       spawn_cap=8, group_size=(2, 4), temperament="flee", traits=("glow", "hide"),
       loot=(("glow_goop", 1, 1, 1.0),), texture="firefly.png"),
    _s("giant_isopod", "Giant Isopod", AQUATIC, 10, 0.85, 0.45, 0.45, 0x857A6C, 0xB9AEA0,
       model="insect", biomes=_WATER, spawn_weight=4, spawn_cap=3, traits=("hide",),
       temperament="neutral", variants=("brown", "blue"), loot=(("morsel", 0, 1, 0.5),)),
    _s("giraffe", "Giraffe", GROUNDED, 30, 1.35, 3.25, 0.9, 0xD7AF67, 0x765034,
       model="longneck", biomes=("plains", "desert"), spawn_weight=4, spawn_cap=4,
       group_size=(1, 3), temperament="neutral", capturable=False,
       loot=(("hide", 1, 2, 0.8),), texture="giraffe.png", attack_damage=3.0),
    _s("great_white_shark", "Great White Shark", AQUATIC, 35, 2.0, 1.25, 1.55, 0x75858A, 0xD7D8D2,
       model="fish", biomes=_WATER, spawn_weight=2, spawn_cap=1, temperament="neutral",
       capturable=False, loot=(("tooth", 0, 2, 0.75),), attack_damage=6.0),
    _s("hedgehog", "Hedgehog", GROUNDED, 5, 0.55, 0.45, 0.5, 0x6E503C, 0xD4BE9B,
       biomes=("forest", "plains"), spawn_weight=8, spawn_cap=4, temperament="flee",
       traits=("hide",), variants=("brown", "dark", "white"), loot=(("morsel", 0, 1, 0.25),)),
    _s("hippo", "Hippo", GROUNDED, 40, 1.8, 1.65, 0.75, 0x817477, 0xB19A9D,
       biomes=("plains", "forest"), spawn_weight=4, spawn_cap=3, group_size=(1, 3),
       temperament="neutral", traits=("amphibious",), capturable=False,
       loot=(("hide", 1, 2, 0.8), ("fat", 0, 1, 0.5),), attack_damage=5.0),
    _s("jellyfish", "Jellyfish", AQUATIC, 4, 0.65, 0.8, 0.35, 0x8DB6D9, 0xD4E6EE,
       model="jellyfish", biomes=_WATER, spawn_weight=7, spawn_cap=6, group_size=(1, 3),
       traits=("glow",), variants=("blue", "pink", "orange", "green", "white")),
    _s("jungle_scorpion", "Jungle Scorpion", GROUNDED, 9, 0.7, 0.4, 0.65, 0x3B4831, 0x171D15,
       model="scorpion", biomes=("forest",), spawn_weight=5, spawn_cap=3,
       temperament="neutral", traits=("hide",), variants=("green", "black"),
       loot=(("scorpion_poison_gland", 0, 1, 0.5),), attack_damage=2.0),
    _s("komodo_dragon", "Komodo Dragon", GROUNDED, 25, 1.35, 0.8, 0.85, 0x766B4C, 0xB0A276,
       model="reptile", biomes=("desert", "plains"), spawn_weight=3, spawn_cap=2,
       temperament="neutral", capturable=False, loot=(("hide", 0, 1, 0.6), ("tooth", 0, 1, 0.35),),
       attack_damage=4.0),
    _s("lion", "Lion", GROUNDED, 28, 1.2, 1.3, 1.15, 0xC49A58, 0x69472D,
       biomes=("plains", "desert"), spawn_weight=4, spawn_cap=4, group_size=(1, 3),
       temperament="neutral", traits=("sleep",), capturable=False,
       loot=(("bushmeat", 0, 1, 0.5), ("tooth", 0, 1, 0.3),), texture="lion.png",
       attack_damage=4.0),
    _s("lizard", "Lizard", GROUNDED, 5, 0.65, 0.35, 0.9, 0x65944B, 0xC0CC79,
       model="reptile", biomes=("forest", "plains", "desert"), spawn_weight=9,
       spawn_cap=4, temperament="flee", variants=("green", "brown", "leopard_gecko"),
       loot=(("lizard_tail", 0, 1, 0.35),)),
    _s("mammoth", "Mammoth", GROUNDED, 60, 2.35, 2.9, 0.65, 0x614937, 0xB8A58C,
       biomes=_COLD, spawn_weight=2, spawn_cap=2, temperament="neutral", capturable=False,
       loot=(("mammoth_meat", 1, 2, 1.0), ("fur", 1, 2, 0.8),), attack_damage=7.0),
    _s("mole", "Mole", GROUNDED, 5, 0.55, 0.4, 0.5, 0x51473F, 0xD2A8A0,
       biomes=("forest", "plains", "taiga"), spawn_weight=7, spawn_cap=3,
       temperament="flee", traits=("hide", "burrow")),
    _s("ostrich", "Ostrich", GROUNDED, 18, 0.95, 1.9, 1.45, 0x3D3A35, 0xE5D6BD,
       model="bird", biomes=("desert", "plains"), spawn_weight=5, spawn_cap=4,
       group_size=(1, 3), temperament="flee", traits=("egg", "hide"), capturable=False,
       loot=(("drumstick", 1, 2, 1.0), ("feather", 0, 2, 0.8)),
       egg_item="ostrich_egg", egg_interval=130.0),
    _s("piranha", "Piranha", AQUATIC, 6, 0.65, 0.4, 1.35, 0x738078, 0xB64C3D,
       model="fish", biomes=_WATER, spawn_weight=7, spawn_cap=7, group_size=(2, 4),
       temperament="neutral", traits=("school",), loot=(("piranha", 1, 1, 1.0),),
       attack_damage=2.0),
    _s("rat", "Rat", GROUNDED, 4, 0.55, 0.4, 0.95, 0x6B625B, 0xC39E96,
       model="rodent", biomes=("forest", "plains", "taiga", "mountains"), spawn_weight=9,
       spawn_cap=5, temperament="flee", variants=("brown", "black", "white"),
       loot=(("morsel", 0, 1, 0.4),)),
    _s("ray", "Ray", AQUATIC, 10, 1.2, 0.4, 0.95, 0x687D82, 0xB5C3BD,
       model="ray", biomes=_WATER, spawn_weight=5, spawn_cap=4,
       variants=("stingray", "eagle_ray", "mobula_ray")),
    _s("rhino", "Rhino", GROUNDED, 40, 1.65, 1.8, 0.95, 0x85847D, 0xD2C9B6,
       biomes=("plains", "desert"), spawn_weight=3, spawn_cap=2, temperament="neutral",
       capturable=False, loot=(("hide", 1, 2, 0.9),), attack_damage=6.0),
    _s("snail", "Snail", GROUNDED, 3, 0.45, 0.35, 0.16, 0x9D7D52, 0xD1B47B,
       model="snail", biomes=("forest", "plains"), spawn_weight=8, spawn_cap=4,
       traits=("hide", "egg"), variants=("brown", "blue", "red", "yellow"),
       loot=(("snail_shell", 0, 1, 0.6),), egg_item="snail_eggs", egg_interval=140.0),
    _s("snake", "Snake", GROUNDED, 8, 0.85, 0.3, 0.8, 0x527544, 0xC5B65D,
       model="snake", biomes=("forest", "plains", "desert"), spawn_weight=6,
       spawn_cap=3, temperament="neutral", variants=("green", "coral", "rattle", "cave"),
       loot=(("tooth", 0, 1, 0.25),), attack_damage=2.0),
    _s("starfish", "Starfish", AQUATIC, 4, 0.55, 0.2, 0.12, 0xD26C42, 0xF0B467,
       model="starfish", biomes=_WATER, spawn_weight=8, spawn_cap=5,
       traits=("stationary",), variants=("red", "blue", "orange", "purple")),
    _s("tiger", "Tiger", GROUNDED, 30, 1.2, 1.25, 1.2, 0xC87B35, 0x25201C,
       biomes=("forest", "plains", "taiga"), spawn_weight=3, spawn_cap=2,
       temperament="neutral", traits=("sleep",), variants=("orange", "white", "leopard"),
       capturable=False, loot=(("bushmeat", 0, 1, 0.5), ("tooth", 0, 1, 0.3),),
       texture="tiger.png", attack_damage=5.0),
    _s("tortoise", "Tortoise", GROUNDED, 12, 0.8, 0.55, 0.3, 0x657044, 0x7C6845,
       model="tortoise", biomes=("forest", "plains", "desert"), spawn_weight=6,
       spawn_cap=3, temperament="flee", traits=("hide", "egg"), variants=("green", "brown", "black"),
       egg_item="tortoise_egg", egg_interval=160.0),
    _s("turkey", "Turkey", GROUNDED, 7, 0.7, 0.85, 0.8, 0x57483A, 0xA54C3D,
       model="bird", biomes=("forest", "plains"), spawn_weight=8, spawn_cap=5,
       group_size=(1, 3), temperament="flee", traits=("egg",),
       loot=(("drumstick", 1, 2, 1.0), ("feather", 0, 2, 0.8)),
       egg_item="egg", egg_interval=85.0),
    _s("vulture", "Vulture", FLYING, 12, 0.8, 0.9, 1.35, 0x4C4640, 0xC0A693,
       model="bird", biomes=("desert", "plains", "mountains"), spawn_weight=5,
       spawn_cap=4, temperament="neutral", capturable=False,
       loot=(("feather", 0, 2, 0.8),), attack_damage=2.0),
    _s("whale", "Whale", AQUATIC, 60, 3.0, 2.0, 0.85, 0x485D69, 0xB4C1C4,
       model="fish", biomes=_WATER, spawn_weight=1, spawn_cap=1, temperament="neutral",
       capturable=False, loot=(("fat", 1, 2, 0.8),), texture="whale.png", attack_damage=5.0),
    _s("zebra", "Zebra", GROUNDED, 20, 1.05, 1.55, 1.3, 0xE4E0D5, 0x2D2B28,
       biomes=("plains", "desert"), spawn_weight=7, spawn_cap=5, group_size=(1, 4),
       temperament="flee", capturable=False, loot=(("hide", 0, 1, 0.6),),
       texture="zebra.png"),
)


SPECIES = {definition.entity_id: definition for definition in DEFINITIONS}
SPECIES_DEFS = SPECIES  # Convenient public alias for registry/test consumers.
TECHNICAL_ENTITIES = frozenset(("carried_food", "dirt_trail", "lizard_tail"))
LOOT_ITEMS = frozenset(
    drop[0] for definition in DEFINITIONS for drop in definition.loot
    if drop[0] not in ("feather", "egg")
)
EGG_ITEMS = frozenset(
    definition.egg_item for definition in DEFINITIONS
    if definition.egg_item and definition.egg_item != "egg"
)

assert len(DEFINITIONS) == 47, "Naturalist wildlife registry must contain exactly 47 species"
assert len(SPECIES) == len(DEFINITIONS), "Naturalist species ids must be unique"
assert not TECHNICAL_ENTITIES.intersection(SPECIES)


__all__ = [
    "AQUATIC", "DEFINITIONS", "EGG_ITEMS", "FLYING", "GROUNDED", "LOOT_ITEMS",
    "SPECIES", "SPECIES_DEFS", "TECHNICAL_ENTITIES", "SpeciesDef",
]
