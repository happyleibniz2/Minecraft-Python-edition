"""Declarative content/element API example.

Demonstrates the unified ``register_element`` surface: a handful of game
content kinds declared in one place, a working ``/ruby`` command, and a listener
that reacts to *other* mods' element registrations.  Copy this directory into
``mods/`` to install it.

Everything here is rolled back automatically if the mod is disabled, fails, or
the game shuts down -- you never have to clean up by hand.
"""

# Elements are plain data plus optional callables.  Each kind has a validated
# schema (see game/Mod/forge/content_api.py); a wrong field raises a clear
# error at registration time instead of failing mysteriously later.


def pre_init(api):
    # Subscribe first so this listener also sees the registrations below (and
    # anything any other mod declares afterwards).  element_registered fires
    # synchronously, so subscribing after registering would miss those events.
    api.subscribe("element_registered", on_element_registered)

    # --- generic content declarations -----------------------------------
    api.register_element(
        "enchantment", "ruby_aspect",
        max_level=2, weight=6, type="weapon",
    )
    api.register_element(
        "biome", "ruby_caves",
        temperature=0.9, precipitation=0.4,
        surface=["stone", "ruby_block"],
    )
    api.register_element(
        "recipe", "ruby_block",
        result="ruby_block", count=1,
        shape=["##", "##"], key={"#": "ruby"},
    )
    api.register_element(
        "tool", "ruby_pickaxe",
        tool_kind="pickaxe", tier="ruby",
        damage=5, durability=1800, efficiency=9.0,
    )
    api.register_element(
        "advancement", "ruby_master",
        display="Ruby Master", parent="adventure/root",
        description="Craft a full set of ruby tools.",
    )
    api.register_element(
        "villager_trade", "ruby_for_emerald",
        profession="armorer", input="emerald", output="ruby", count=4,
    )
    api.register_element("game_rule", "rubyOreEnabled", value=True)

    # --- engine-integrated kinds ----------------------------------------
    # block/item delegate to the existing texture pipeline; living_entity
    # delegates when you pass a callable factory.
    api.register_element(
        "block", "ruby_block",
        textures="textures/blocks/diamond_block.png",
    )
    api.register_element(
        "item", "ruby",
        texture="textures/items/diamond.png", stack_size=64,
    )

    # --- a working command ------------------------------------------------
    api.register_command(
        "ruby", give_ruby,
        description="Hand yourself a ruby (alias: /rb).",
        aliases=("rb",),
    )


def give_ruby(scene, args, raw):
    """``/ruby [count]`` -- a command handler receives scene, args and raw text."""
    count = 1
    if args:
        try:
            count = max(1, int(args[0]))
        except ValueError:
            pass
    gui = getattr(scene, "gui", None)
    if gui is not None:
        gui.showText("Dropped " + str(count) + " ruby(ies)")
    drops = getattr(scene, "droppedBlock", None)
    if drops is not None:
        player = getattr(scene, "player", None)
        position = player.position if player is not None else (0, 64, 0)
        drops.addBlock(position, "ruby", count=count)


registered_elements = []


def on_element_registered(kind, element_id, owner, element):
    """Called for every element registration, including other mods'."""
    # Keep the listener cheap: record the id, never retain the scene.
    registered_elements.append(owner + ":" + kind + "/" + element_id)