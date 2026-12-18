"""Index the running game's ingredients and shapeless recipes. No parallel recipe database."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from game import Items, crafting
from game.SlotMechanics import is_empty, normalize


@dataclass(frozen=True)
class Recipe:
    inputs: tuple
    output: str
    count: int


class Index:
    def __init__(self):
        self.signature = None
        self.items = (); self.outputs = {}; self.uses = {}; self.last_search = None

    def refresh(self,scene):
        available = (frozenset(getattr(scene,'block',{})) | frozenset(getattr(scene,'inventory_textures',{}))
                     | frozenset(getattr(scene,'spawn_egg_items',{})))
        recipes = tuple(crafting.SHAPELESS_RECIPES.items())
        owners = getattr(getattr(getattr(scene,'mod_loader',None),'api',None),'item_owners',{})
        sig = available, recipes, frozenset(Items.NON_BLOCK_ITEMS),frozenset(owners.items())
        if sig == self.signature: return
        self.signature = sig; self.last_search = None
        items = set(available) | set(Items.NON_BLOCK_ITEMS) | set(Items.all_tools())
        outputs, uses = defaultdict(list), defaultdict(list)
        for ingredients,(result,count) in recipes:
            if not crafting.recipe_enabled(scene,result): continue
            r = Recipe(tuple(ingredients),result,count); outputs[result].append(r)
            for item in set(ingredients) | {'crafting_table'}: uses[item].append(r)
            items.update(ingredients); items.add(result)
        self.items = tuple(sorted(items - Items.INTERNAL_TEXTURES - {'','debug','piston_head'}))
        self.outputs,self.uses = outputs,uses
        self.owners = dict(owners)

    def search(self,text):
        if self.last_search is None or self.last_search[0]!=text:
            alternatives = [part.casefold().split() for part in text.split('|') if part.strip()]
            matched = tuple(item for item in self.items if not alternatives or any(
                all((word[1:] in self.owners.get(item,'minecraft') if word.startswith('@') else
                     word.replace('_',' ') in item.replace('_',' ').casefold()) for word in group) for group in alternatives))
            self.last_search = text,matched
        return self.last_search[1]


def transfer(scene,owner,recipe):
    """Plan one craft before changing either inventory. Never take the result."""
    if not getattr(owner,'can_craft',True): return False,'Open a crafting grid to fill this recipe'
    if (crafting.SHAPELESS_RECIPES.get(recipe.inputs)!=(recipe.output,recipe.count)
            or not crafting.recipe_enabled(scene,recipe.output)): return False,'Recipe is no longer available'
    if not is_empty(owner.draggingItem): return False,'Put down the held stack first'
    inv = scene.player.inventory; slots = inv.inventory
    grid = owner.grid if hasattr(owner,'grid') else slots
    need = Counter(recipe.inputs); empty = []
    for cell in owner.GRID_SLOTS:
        stack = grid[cell]
        if is_empty(stack): empty.append(cell)
        elif need[stack[0]]: need[stack[0]]-=1
        else: return False,'Clear unrelated crafting inputs first'
    if sum(need.values())>len(empty): return False,'Use a larger crafting grid'
    plan = []; spent = Counter()
    for item in need.elements():
        src = next((i for i in (*inv.STORAGE_SLOTS,*inv.HOTBAR_SLOTS) if slots[i][0]==item
                    and slots[i][1]>spent[i] and i not in inv.durability),None)
        if src is None: return False,'Missing ingredient: '+item
        spent[src]+=1; plan.append((src,empty[len(plan)]))
    for src,dst in plan:
        single = normalize(slots[src]); single[1]=1; grid[dst] = single
        slots[src][1]-=1
        if not slots[src][1]: slots[src]=['',0]
    if hasattr(owner,'refreshResult'): owner.refreshResult()
    else: owner.refreshCraftingResult()
    return True,'Inputs ready — take the result to craft'
