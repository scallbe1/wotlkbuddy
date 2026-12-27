"""Open the bag, box or bundle a quest gave him; what he needs is inside.

Live 20261227: The Warsong Reports came with a Bundle of Reports. It was never
opened, so the Warsong Scout had nothing to take from him.
Data: quest_containers.tsv, every quest whose start item can be opened.
"""
from functools import lru_cache
from importlib import resources
from time import monotonic, sleep as real_sleep
from types import SimpleNamespace

from wotlkbuddy.live.control import LiveControlError

_looked = set()     # (character, quest): opened or not in the bags


@lru_cache(maxsize=1)
def quest_containers():
    """Quest id -> (item, its name)."""
    text = resources.files('wotlkbuddy.questing').joinpath('quest_containers.tsv').read_text('utf-8')
    rows = [line.split('\t') for line in text.splitlines() if line and not line.startswith('#')]
    return {int(quest): (int(item), name) for quest, item, name in rows}


def open_quest_containers(*, cap, driver, log, sleep=real_sleep, now=monotonic):
    state = cap()
    guid = state.player.guid
    waiting = [q for q in state.quests if q.quest_id in quest_containers() and (guid, q.quest_id) not in _looked]
    if (not waiting or state.player.in_combat or state.player.dead or state.merchant_open
            or state.dialog is not None and state.dialog.kind != 'none'):
        return
    for quest in waiting:
        item, name = quest_containers()[quest.quest_id]
        try:
            open_one(item, name, quest, cap=cap, driver=driver, log=log, sleep=sleep, now=now)
        except LiveControlError as exc:
            log(f'{name} from {quest.title!r}: {exc}')
        _looked.add((guid, quest.quest_id))


def open_one(item, name, quest, *, cap, driver, log, sleep, now):
    from wotlkbuddy.questing.hunt_loot import take_loot_slots
    from wotlkbuddy.questing.summon_quests import item_count
    if not item_count(item, cap=cap, driver=driver, sleep=sleep):
        return
    state = cap()
    if state.tracked_item_id != item or not state.tracked_item_slot:
        raise LiveControlError('its place in the bags is not known')

    def fresh(previous):
        for _ in range(10):
            sleep(.3)
            state = cap()
            if state.sequence != previous.sequence:
                return state
        raise LiveControlError('Telemetry stalled')

    log(f'Opening {name}, which came with {quest.title!r}')
    driver.chat('/use {} {}'.format(*state.tracked_item_slot))
    deadline = now()+6
    while now() < deadline:
        state = fresh(state)
        if state.loot_open:
            take_loot_slots(state, driver=driver, fresh=fresh, stats=SimpleNamespace(skipped=0, confirmed=0), log=log)
            break
        if state.player.in_combat:
            raise LiveControlError('attacked while opening it')
    left = item_count(item, cap=cap, driver=driver, sleep=sleep)
    log(f'{name}: ' + ('still in the bags after opening it' if left else 'opened, its contents are in the bags'))
