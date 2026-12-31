"""Alchemy: brew healing potions, buy vials, and learn from the trainers."""
from time import monotonic, sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import WorldPositionError
from wotlkbuddy.professions.catalog import (BRIARTHORN, BRUISEWEED, EMPTY_VIAL, GREATER, HEALING, HERB_BY_ITEM,
    LEADED_VIAL, LESSER, MINOR, PEACEBLOOM, POTIONS, REAGENTS, RECIPES, SILVERLEAF, TRAINERS, VIAL_SELLERS,
    VIALS, craft_chance, held)

STACK = 20                 # potions per bag slot, and one full supply
VIAL_PACK = 5              # everything else (a teleport rune) comes singly
RETRY_SECONDS = 1800.      # after a trainer or seller he could not use
STALLED_SECONDS = 9.       # a brew takes 3 seconds; no new potion for three of them has ended


def possible(potion, row, state):
    """How many the bags can pay for, leaving what journal quests need."""
    from wotlkbuddy.questing.quest_items import spare
    return min(spare(i, held(row, i), state) for i in potion.reagents)


def next_brew(row, state):
    """(potion, how many) to brew now, best potion first; None when there is nothing to do."""
    better = held(row, HEALING.item)+held(row, GREATER.item)
    for potion in (GREATER, HEALING):
        if row.knows(potion.craft) and (n := possible(potion, row, state)) > 0:
            return potion, n
    if row.knows(LESSER.craft):
        n = possible(LESSER, row, state)
        if row.knows(HEALING.craft):
            # Briarthorn goes into Healing Potions first.
            n = min(n, held(row, BRIARTHORN)-held(row, BRUISEWEED))
            if better+held(row, LESSER.item) >= STACK:
                n = 0
        if n > 0:
            return LESSER, n
    if row.knows(MINOR.craft) and minors_useful(row) and (n := possible(MINOR, row, state)) > 0:
        return MINOR, n
    return None


def minors_useful(row):
    return craft_chance(MINOR, row.alchemy) > 0 or not row.knows(HEALING.craft)


def reagent_sale_allowed(item, row):
    """None for an unrelated item; False for a herb, vial or potion his brewing uses, or a recipe to learn."""
    if item.item_id in RECIPES and item.item_id not in KNOWN_RECIPES:
        return False if row is not None and (row.alchemy > 0 or row.free_slots > 0) else None
    if item.item_id not in REAGENTS or row is None:
        return None
    if row.alchemy <= 0 and row.free_slots <= 0:
        return None
    if item.item_id in (PEACEBLOOM, SILVERLEAF, EMPTY_VIAL) and row.alchemy > 0 and not minors_useful(row):
        return None
    return False


def extra_herbs(items, row):
    """The ids of the herb stacks past the first of a kind: a stack brews a stack of potions.

    The operator 20261229: 'sell extra stacks of herbs, we have tons of briarthorn, unless we're
    going to make potions'. There were 49, and no Bruiseweed to brew them with.
    """
    out, kept = set(), {}
    for i in sorted((i for i in items if i.item_id in HERB_BY_ITEM), key=lambda i: -i.quantity):
        if row is not None and kept.get(i.item_id, 0) >= STACK:
            out.add(id(i))
        kept[i.item_id] = kept.get(i.item_id, 0)+i.quantity
    return out


def vials_wanted(row, state, money):
    """{vial: packs of five} for the herbs he carries, plus a stack for the next ones."""
    from wotlkbuddy.questing.quest_items import spare
    low = min(spare(i, held(row, i), state) for i in (PEACEBLOOM, SILVERLEAF)) if minors_useful(row) else 0
    want = {EMPTY_VIAL: low-held(row, EMPTY_VIAL),
            LEADED_VIAL: STACK-held(row, LEADED_VIAL) if row.knows(HEALING.craft) else 0}
    prices = {EMPTY_VIAL: 20, LEADED_VIAL: 200}
    packs = {}
    for item in VIALS:
        n = min(-(-want[item]//VIAL_PACK), money//prices[item])
        if n > 0:
            packs[item] = n
            money -= n*prices[item]
    return packs


def lessons(row, level, money):
    """[(profession, what, lowest trainer cap that teaches it)] he can learn and pay for now."""
    out = []
    for name, skill, cap, artisan_level, artisan_cost in (
            ('Herbalism', row.herbalism, row.herbalism_cap, 25, 50000),
            ('Alchemy', row.alchemy, row.alchemy_cap, 35, 50000)):
        if skill <= 0:
            if level >= 5 and money >= 20 and room_for_both(row):
                out.append((name, f'Apprentice {name}', 75))
            continue
        for at, want_level, cost, new_cap in ((50, 10, 500, 150), (125, 20 if name == 'Alchemy' else 10, 5000, 225),
                                              (200, artisan_level, artisan_cost, 300)):
            if cap == new_cap-75 and skill >= at and level >= want_level and money >= cost:
                out.append((name, f'{name} up to {new_cap}', new_cap))
    if row.alchemy > 0 and row.recipes >= 0:
        for potion, cost, cap in ((LESSER, 250, 75), (HEALING, 4000, 150), (GREATER, 5000, 225)):
            if not row.knows(potion.craft) and row.alchemy >= potion.skill and money >= cost:
                out.append(('Alchemy', potion.name, cap))
    return out


def room_for_both(row):
    """One without the other makes no potions, and he can have two main professions."""
    missing = (row.herbalism <= 0)+(row.alchemy <= 0)
    return row.free_slots < 0 or row.free_slots >= missing


def lesson_filter(name, rank):
    """The two professions and the healing potions; nothing else on the trainer's list."""
    label = (name or '').strip().lower()
    return (label.endswith(('herbalist', 'herbalism', 'alchemist', 'alchemy'))
            or label in {p.name.lower() for p in POTIONS})


def nearest_npc(people, *, spawns, world, inn=None):
    """(npc, position, yards) reached soonest; `inn` is where a ready Hearthstone lands him."""
    best = None
    for npc in people:
        for spawn in spawns.find(npc.entry, world.map_id, 100):
            yards = spawn.position.distance_to(world.position)
            if inn is not None:
                yards = min(yards, 150.+spawn.position.distance_to(inn))
            if best is None or yards < best[2]:
                best = npc, spawn.position, yards
    return best


def trainer_for(due, row, skip=(), **where):
    """The nearest trainer that teaches one of the due lessons, and every lesson he covers."""
    skill = {'Herbalism': row.herbalism, 'Alchemy': row.alchemy}

    def taught(t):
        return [what for p, what, cap in due if p == t.profession and cap <= t.cap and skill[p] >= t.least]
    found = nearest_npc([t for t in TRAINERS if t.entry not in skip and taught(t)], **where)
    return found and (*found, taught(found[0]))


def buy_vials(packs, seller, *, capture, driver, log, sleep=real_sleep, now=monotonic):
    from wotlkbuddy.questing.merchant import _capture_fresh, verify_merchant_state, wait_merchant_closed
    from wotlkbuddy.questing.quest_vendor import open_purchase_window
    state = capture()
    guid, merchant = state.player.guid, state.player.target_guid

    def guard(s):
        verify_merchant_state(s, guid=guid, merchant_guid=merchant, npc_name=seller.name,
                              npc_id=seller.entry, driver=driver, transaction_started=True)

    def fresh(s):
        return _capture_fresh(capture, s, guard, sleep=sleep, now=now)
    guard(state)
    state = open_purchase_window(state, driver=driver, fresh=fresh)
    try:
        for item, wanted in packs.items():
            pack = VIAL_PACK if item in VIALS else 1
            while wanted > 0 and state.professions is not None and state.resources.free_bag_slots > 0:
                n, before = min(9, wanted), held(state.professions, item)
                driver.chat(f'/wbtbuyvials {item} {seller.entry} {n}')
                for _ in range(16):
                    state = fresh(state)
                    if state.professions and held(state.professions, item) >= before+n*pack:
                        break
                else:
                    log(f'{seller.name} did not sell {n*pack} of item {item}; not trying again')
                    return state
                wanted -= n
                log(f'Bought {n*pack} of item {item} from {seller.name}; {held(state.professions, item)} in the bags')
        return state
    finally:
        seen = capture()
        guard(seen)
        if seen.merchant_open:
            driver.chat('/click MerchantFrameCloseButton')
            wait_merchant_closed(seen, capture=capture, guard=guard, sleep=sleep, now=now,
                                 npc_name=seller.name, log=log)


KNOWN_RECIPES = set()      # tried, and it stayed in the bag: he knows it already, and it may be sold


def learn_recipes(state, *, capture, driver, log, sleep=real_sleep):
    """Read the recipes in his bags that his Alchemy is high enough for.

    The operator 20261230, a Recipe: Elixir of Minor Agility (Alchemy 50): 'he should keep that and learn it when he can'.
    """
    row = getattr(state, 'professions', None)
    if row is None or row.alchemy <= 0 or not getattr(state, 'inventory_sale_scan', False):
        return state

    def there(s, item):
        return any(i.item_id == item for i in s.merchant_items)
    for item in dict.fromkeys(i.item_id for i in state.merchant_items if i.item_id in RECIPES):
        name, skill = RECIPES[item]
        if item in KNOWN_RECIPES or skill > row.alchemy:
            continue
        sleep(1.6)                  # the global cooldown
        state = capture()
        at = next((i for i in state.merchant_items if i.item_id == item), None)
        if at is None or not quiet(state, driver):
            break
        driver.chat(f'/use {at.bag} {at.slot}')
        for _ in range(16):
            sleep(.5)
            state = capture()
            if not quiet(state, driver) or state.inventory_sale_scan and not there(state, item):
                break
        if state.inventory_sale_scan and not there(state, item):
            log(f'Alchemy: learned {name}')
        elif not quiet(state, driver):
            break
        else:
            KNOWN_RECIPES.add(item)
            log(f'Alchemy: {name} taught him nothing; it may be sold')
    return state


def quiet(state, driver):
    """Standing still with nothing open: brewing cannot get in the way of anything."""
    return (not state.truncated and not state.player.dead and not state.player.in_combat
            and state.resources is not None and not state.merchant_open and not state.trainer_open
            and not state.loot_open and (not state.dialog or state.dialog.kind == 'none')
            and driver.wow_is_foreground() and not driver.emergency_stop_requested())


def brew(state, *, capture, driver, log, look=False, sleep=real_sleep, now=monotonic):
    """Brew everything worth brewing from the bags. Stops at once for a fight.

    look: open the window even with nothing to brew, to see what a trainer just taught.
    """
    row = getattr(state, 'professions', None)
    if (row is None or row.alchemy <= 0 or not quiet(state, driver)
            or (not look and row.recipes >= 0 and next_brew(row, state) is None)):
        return state
    from wotlkbuddy.questing.activity_priority_hud import activity_priority
    guid = state.player.guid

    def fresh(delay=.5):
        sleep(delay)
        s = capture()
        if s.player.guid != guid or not quiet(s, driver):
            raise LiveControlError('Brewing interrupted by a fight, focus or another window')
        return s
    driver.chat('/wbtbrew open')
    try:
        for _ in range(8):
            state = fresh()
            if state.professions and state.professions.window_open and state.professions.recipes >= 0:
                break
        else:
            log('Alchemy: the brewing window did not open; not brewing now')
            return state
        with activity_priority(driver, 'brewing'):
            while (choice := next_brew(state.professions, state)) is not None:
                if state.resources.free_bag_slots < 1:
                    log('Alchemy: no free bag slot for more potions')
                    break
                state, made = brew_batch(state, *choice, fresh=fresh, driver=driver, log=log, now=now)
                if not made:
                    break
        return state
    finally:
        if driver.wow_is_foreground() and not driver.emergency_stop_requested():
            driver.chat('/wbtbrew close')


def brew_batch(state, potion, count, *, fresh, driver, log, now):
    count = min(count, STACK)
    before, skill = held(state.professions, potion.item), state.professions.alchemy
    driver.chat(f'/wbtbrew {potion.craft} {count}')
    have, changed = before, now()
    while have < before+count and now()-changed < STALLED_SECONDS:
        state = fresh()
        row = state.professions
        if row is not None and held(row, potion.item) > have:
            have, changed = held(row, potion.item), now()
    row = state.professions
    log(f'Alchemy: brewed {have-before} of {count} {potion.name}; {have} in the bags'
        + (f'; skill {skill}->{row.alchemy}/{row.alchemy_cap}' if row else ''))
    return state, have > before and row is not None


def brew_at_safe_stop(state, *, capture, driver, log, look=False):
    try:
        state = learn_recipes(state, capture=capture, driver=driver, log=log)
        return brew(state, capture=capture, driver=driver, log=log, look=look)
    except (ValueError, LiveControlError) as exc:
        log(f'Alchemy: put off: {exc}')
        return capture()


def settle_fight(exc, *, capture, driver):
    """True after fighting off whatever stopped an errand; False when it was not a fight.

    Death, a lost window, Escape and a hand-in next door are not this errand's to handle.
    """
    from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
    state = capture()
    if (isinstance(exc, HuntSliceExpired) or state.truncated or state.player.dead
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        raise exc
    if not state.player.in_combat:
        return False
    driver.on_aggro(state)
    return True


ROOM_TO_LEAVE_TOWN = 10


class Town:
    """Trainers and vial sellers, reached with the ordinary town travel."""

    def __init__(self, *, cap, driver, location, pid, nav, db, log, memory=None,
                 visit=None, train=None, buy=buy_vials):
        from wotlkbuddy.questing.service_travel import visit_service_npc
        from wotlkbuddy.questing.training import train_available_mage_spells
        self.cap, self.driver, self.location, self.pid = cap, driver, location, pid
        self.nav, self.db, self.log = nav, db, log
        self.memory = {} if memory is None else memory   # lasts for the run
        self.calling = None
        self.visit, self.train, self.buy = visit or visit_service_npc, train or train_available_mage_spells, buy

    def where(self):
        from wotlkbuddy.questing.hearth_travel import bound_anchor
        state, world = self.location()
        memory = getattr(self.driver, 'hearth_memory', None)
        ready = getattr(getattr(state, 'hearth', None), 'cooldown_remaining', None) == 0
        anchor = bound_anchor(state, world, memory, self.db) if ready and isinstance(memory, dict) else None
        return state, dict(spawns=self.db, world=world, inn=anchor[1] if anchor else None)

    def call_on(self, npc, position, service):
        from wotlkbuddy.questing.npc_visit import visit_npc

        def serve(result):
            service()
            return result
        self.visit(npc_name=npc.name, npc_id=npc.entry, pid=self.pid, capture=self.cap, driver=self.driver,
                   nav=self.nav, spawns=self.db, visit=visit_npc, destination_hint=position, log=self.log,
                   service=serve)

    def too_far(self, position, reach):
        """Near on the map, but a lift or a long way round: not something he comes past.

        Live 20261230-174404: vials 156 yards off, up on the pillar, and he spent his Hearthstone on them.
        """
        from wotlkbuddy.questing.hearth_travel import walking_cost
        _, world = self.location()
        cost = walking_cost(self.nav, world.map_id, world.position, position)
        return cost is None or cost > 2*reach

    def errand(self, reach=None):
        """One trainer or vial seller he has business with. False when there is none (in reach)."""
        state, where = self.where()
        row = state.professions
        if row is None:
            return False
        skip = {entry for entry, until in self.memory.get('skip', {}).items() if monotonic() < until}
        money = state.resources.money_copper
        due = lessons(row, state.player.level, money)
        found = trainer_for(due, row, skip, **where) if due else None
        if found is not None and (reach is None or found[2] <= reach and not self.too_far(found[1], reach)):
            npc, position, yards, what = found
            self.calling = npc
            self.log(f'{npc.profession}: {npc.name} teaches {", ".join(what)}; going there ({yards:.0f}y)')
            self.call_on(npc, position, lambda: self.train(npc_name=npc.name, npc_id=npc.entry,
                capture=self.cap, driver=self.driver, log=self.log, max_spells=6, name_filter=lesson_filter))
            return True
        packs = vials_wanted(row, state, money) if row.alchemy > 0 else {}
        found = nearest_npc([s for s in VIAL_SELLERS if s.entry not in skip], **where) if packs else None
        if found is None or (reach is not None and (found[2] > reach or self.too_far(found[1], reach))):
            return False
        npc, position, yards = found
        self.calling = npc
        self.log(f'Vials: {npc.name} sells them; going there ({yards:.0f}y)')
        self.call_on(npc, position, lambda: self.buy(packs, npc, capture=self.cap, driver=self.driver, log=self.log))
        return True

    def leave_out(self, why):
        """This one is no use for now; the next nearest gets a turn."""
        if self.calling is None:
            return
        self.memory.setdefault('skip', {})[self.calling.entry] = monotonic()+RETRY_SECONDS
        self.log(f'Professions: {self.calling.name} {why}; not going back for 30 minutes')

    def errands(self, reach=None):
        """Learn, buy and brew until nothing is left to do here."""
        done = False
        for _ in range(8):   # two trainers, vials, and again after new skill
            before, self.calling = self.cap().professions, None
            try:
                if not self.errand(reach):
                    break
            except (LiveControlError, WorldPositionError) as exc:
                if not settle_fight(exc, capture=self.cap, driver=self.driver):
                    if self.calling is None:
                        self.log(f'Professions: put off ({exc})')
                        break
                    self.leave_out(f'could not be used ({exc})')
                continue
            done = True
            after = brew_at_safe_stop(self.cap(), capture=self.cap, driver=self.driver, log=self.log,
                                      look=True).professions
            if after == before:
                self.leave_out('had nothing to teach or sell him')
        if done:
            self.sell_here()
        return done

    def sell_here(self):
        """In town anyway: empty the bags. Live 20261225-143150 he bought vials, left
        with nearly full bags, and had to stop ten minutes later at Durnholde."""
        sell, state = getattr(self.driver, 'service_bag_pressure', None), self.cap()
        room = getattr(getattr(state, 'resources', None), 'free_bag_slots', None)
        if not callable(sell) or room is None or room >= ROOM_TO_LEAVE_TOWN:
            return
        self.log(f'Professions: {room} free bag slots; selling before leaving town')
        try:
            sell(state)
        except LiveControlError as exc:
            if not settle_fight(exc, capture=self.cap, driver=self.driver):
                self.log(f'Professions: selling put off ({exc})')
