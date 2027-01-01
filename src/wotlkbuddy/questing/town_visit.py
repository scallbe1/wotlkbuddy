"""Everything he does in a capital, one after the other, while he is there.

Portal and runes, flight path, selling, better armor, potions. Each of these
was an errand of its own that waited for the quest in hand, looked only a few
steps around him, or found nothing and did not say so. Live 20261227-050609 he
bought his spells in Orgrimmar and turned round for a hand-in in Ashenvale
with none of it done. Now a visit goes down the list once and says what came
of each.
"""
import sqlite3
from time import monotonic

from wotlkbuddy.live.control import LiveControlError

FLIGHT_YARDS = 600.


def city(state, where):
    """The capital he is in, as its teleport row, or None."""
    from wotlkbuddy.questing.teleport import city_at, team_of
    found = city_at(where.map_id, where.position, getattr(state.player, 'zone_name', None))
    return found if found and state.resources is not None and found.team == team_of(state) else None


def errands(args, *, cap, driver, location, pid, nav, db, inventory, profile, profiles_root, log):
    """(name, what does it and returns the outcome in words), in order."""
    from wotlkbuddy.questing import teleport as tp
    shop = dict(cap=cap, driver=driver, nav=nav, db=db, pid=pid, log=log)

    def portal():
        before, lesson = cap(), city(*location())
        if before.professions is None or before.professions.teleports < 0:
            return 'the addon does not say which portals he knows; reinstall it'
        tp.in_the_city(cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db, log=log)
        after = cap()
        if after.professions is None or after.professions.teleports < 0:
            return 'done, not confirmed'
        knows = lesson is not None and tp.knows(after, lesson)
        return (f'{lesson.name} known, {tp.runes(after) or 0} rune(s) in the bags' if knows
                else 'not learned (' + why_no_lesson(after, lesson) + ')')

    def why_no_lesson(state, lesson):
        if lesson is None:
            return 'he is no longer in the city'
        if state.player.level < lesson.level:
            return f'from level {lesson.level}'
        if state.resources.money_copper < lesson.cost+tp.MONEY_KEPT:
            return 'not enough money'
        return f'{lesson.trainer_name} could not be reached or did not teach it'

    def flight():
        return flight_path(args, cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db, log=log)

    def bags():
        from wotlkbuddy.questing.merchant import estimated_vendor_copper, free_bag_space
        worth = estimated_vendor_copper(cap(), profile)
        if worth is None:
            return 'the addon sent no list of what is in his bags'
        if worth <= 0:
            return f'nothing to sell; {cap().resources.free_bag_slots} free slots'
        sale = free_bag_space(profile=profile, profiles_root=profiles_root, pid=pid, capture=cap, driver=driver,
                              nav=nav, spawns=db, min_free_slots=1, force_sale=True, log=log)
        inventory.record_sale(sale)
        return f'sold for {getattr(sale, "copper_received", 0)} copper' if sale is not None else 'nothing sold'

    def armor():
        def so_far():
            return inventory.report.get('armor_purchase_copper', 0), tuple(getattr(driver, 'gear_vendor_memory', ()))
        spent, before = so_far()[0], None
        while before != so_far():       # one vendor at a time, until none has anything more for him
            before = so_far()
            inventory.replenish_armor(start=True, profile=profile, radius=tp.IN_TOWN_YARDS, **shop)
        spent = so_far()[0]-spent
        return f'bought for {spent} copper' if spent else 'no vendor here sells better than he wears for the money he may spend'

    def lessons():
        from wotlkbuddy.professions.craft import Town, brew_at_safe_stop
        from wotlkbuddy.professions.gather import profession_memory
        before = brew_at_safe_stop(cap(), capture=cap, driver=driver, log=log, look=True).professions
        if before is None or before.herbalism <= 0 and before.alchemy <= 0:
            return 'he has no Herbalism or Alchemy'
        Town(cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db, log=log,
             memory=profession_memory(args, cap())).errands(reach=tp.IN_TOWN_YARDS)
        row = cap().professions
        return f'Herbalism {row.herbalism}/{row.herbalism_cap}, Alchemy {row.alchemy}/{row.alchemy_cap}'

    def potions():
        before = inventory.report.get('potion_purchase_copper', 0)
        inventory.replenish_potions(town=True, start=True, profile=profile, **shop)
        spent = inventory.report.get('potion_purchase_copper', 0)-before
        return f'bought for {spent} copper' if spent else 'none needed or none for sale here'
    return (('Portal and runes', portal), ('Flight path', flight), ('Bags', bags), ('Armor and wand', armor),
            ('Herbs and brewing', lessons), ('Potions', potions))


def flight_path(args, *, cap, driver, location, pid, nav, db, log):
    from wotlkbuddy.live.faction_catalog import character_team
    from wotlkbuddy.questing import flightpath_discovery as fd
    state, where = location()
    memory = getattr(args, '_hunt_memory', None)
    memory = memory if isinstance(memory, dict) else {}
    memo = memory.setdefault(state.player.guid, {}).setdefault('flight_discovery', {})
    context, team = fd.discovery_context(db, memo, state.player.guid, log), character_team(state)
    if context is None or team is None:
        return 'no flight data'
    memo['db'] = db
    driver.flight_memo = memo
    network, masters, known, store, realm = context
    near = fd.nearby_flightmasters(network, masters, db, where.map_id, where.position, team, radius=FLIGHT_YARDS)
    if not near:
        return 'no flight master here'
    new = next((c for c in near if c.node.node_id not in known), None)
    if new is None:
        return f'{near[0].node.name} already known'
    fd.learn_flightmaster(new, network, cap=cap, driver=driver, nav=nav, db=db, pid=pid, owner=state.player.guid,
                          known=known, store=store, realm=realm, log=log, far=True)
    return f'{new.node.name} learned' if new.node.node_id in known else f'{new.node.name} not confirmed'


def usable(state, driver):
    return not (state.truncated or state.player.dead or state.player.in_combat or state.resources is None
                or driver.emergency_stop_requested() or not driver.wow_is_foreground())


def town_visit(args, *, cap, driver, location, pid, nav, db, inventory, profile, profiles_root, log, todo=None):
    """Go down the list once per visit. True when this cycle did any of it."""
    state, where = location()
    memory = getattr(args, '_hunt_memory', None)
    if db is None or not isinstance(memory, dict) or not usable(state, driver):
        return False
    memo = memory.setdefault(state.player.guid, {}).setdefault('town_visit', {})
    here = city(state, where)
    if here is None:
        memo.clear()
        return False
    from wotlkbuddy.questing.quest_batching import hand_in_here
    from wotlkbuddy.questing.timed_quests import in_hand
    ready = hand_in_here(args, profile, state, where)
    if ready is not None:
        log(f'In the city: handing in {ready.title!r} before the errands here')
        return True
    if in_hand(args, state) is not None:
        return True             # a quest against the clock: the errands wait
    if memo.get('city') != here.trainer:
        memo.clear()
        memo.update(city=here.trainer, done=set())
        log('In the city: portal, flight path, bags, armor and potions before he goes back to questing')
    did = False
    for name, run in todo or errands(args, cap=cap, driver=driver, location=location, pid=pid, nav=nav, db=db,
                                     inventory=inventory, profile=profile, profiles_root=profiles_root, log=log):
        if name in memo['done']:
            continue
        did, began = True, monotonic()
        try:
            outcome = run()
        except (LiveControlError, OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
            if not usable(cap(), driver):
                raise               # a fight, or the operator: the supervisor's; he takes this errand up again after it
            outcome = f'put off ({exc})'
        memo['done'].add(name)
        log(f'Town visit: {name}: {outcome} ({monotonic()-began:.0f}s)')
    return did
