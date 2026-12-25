"""Walk to a herb and pick it, with the travel and clicking that quest objects use."""
from time import monotonic, sleep
from types import SimpleNamespace

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.professions.catalog import held

PICK_SECONDS = 6.


def walk_to(point, *, cap, driver, nav, pid, log, max_seconds=900):
    from wotlkbuddy.live.world_position import verified_live_position
    from wotlkbuddy.live.world_travel import follow_world_path
    from wotlkbuddy.questing.gameobject_quests import navigate_object_destination
    from wotlkbuddy.questing.summon_session import object_block_reason
    first = cap()
    owner, reason_for = first.player.guid, object_block_reason(driver)

    def guard(s):
        if reason := reason_for(s, owner):
            raise LiveControlError(f'Herb walk stopped: {reason}')

    def fresh(s, delay=.2):
        for _ in range(8):
            sleep(delay)
            newer = cap()
            guard(newer)
            if newer.sequence != s.sequence:
                return newer
        raise LiveControlError('Herb walk telemetry stalled')
    guard(first)
    return navigate_object_destination(first, point, pid=pid, capture=cap, guard=guard, driver=driver, nav=nav,
        world_position=lambda s: verified_live_position(s, pid=pid), travel=follow_world_path,
        goal=SimpleNamespace(quest_id=0), started=monotonic(), max_seconds=max_seconds, now=monotonic,
        sleep=sleep, log=log, fresh=fresh)


def pick_object(node, herb, *, profile, cap, driver, nav, db, pid, log, observe):
    from wotlkbuddy.questing.object_rewards import execute_object_delivery
    from wotlkbuddy.questing.profile import OrderStep
    from wotlkbuddy.questing.summon_session import object_block_reason
    step = OrderStep('turnin', name=herb.name, entry=node.entry, npc_name=herb.name,
                     world_position=node.position, giver_type='object')
    return execute_object_delivery(step, profile=profile, quest_id=0, pid=pid, capture=cap, driver=driver,
        nav=nav, spawns=db, log=log, block_reason=object_block_reason(driver),
        observe_objects=lambda s: tuple(o for o in observe(s) if o.guid == node.guid),
        after_click=lambda step, **kw: gathered(herb, **kw))


def gathered(herb, *, initial, capture, driver, log, now=monotonic, pause=sleep):
    """Wait out the picking, empty the loot window, and check the herb is in the bags."""
    from wotlkbuddy.questing.gameobject_quests import collect_object_loot
    from wotlkbuddy.questing.hunt_attack import last_error
    before, skill = held(initial.professions, herb.item), initial.professions.herbalism
    state, started = initial, now()

    def fresh(s):
        for _ in range(10):
            pause(.2)
            newer = capture()
            if newer.player.in_combat or newer.player.dead:
                raise LiveControlError('A fight interrupted the picking')
            if newer.sequence != s.sequence:
                return newer
        raise LiveControlError('Herb telemetry stalled')
    while now()-started < PICK_SECONDS:
        state = fresh(state)
        if state.loot_open is True and state.loot_count:
            state = fresh(collect_object_loot(state, driver=driver, fresh=fresh))
        row = state.professions
        if row is not None and held(row, herb.item) > before:
            log(f'Herbs: picked {held(row, herb.item)-before} {herb.name}; {held(row, herb.item)} in the bags; '
                f'Herbalism {skill}->{row.herbalism}')
            return state
    raise LiveControlError(f'the click gave no {herb.name}{last_error(state)}')
