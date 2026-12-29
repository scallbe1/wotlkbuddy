"""Live 20261224-003517: WANTED: Syndicate Personnel was done, the stone was ready and set to
Tarren Mill, where the quest ends. The bot did not know whose inn 'Tarren Mill' is, tried to walk
out through the camp, died, and then said 'no known inn elsewhere'."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import hearth_travel

SHAY = Vec3(-5.97, -942.28, 57.16)
CAMP = Vec3(-609.24, -1063.32, 65.88)
DARTHALIA = Vec3(-33.36, -927.89, 54.53)


def test_the_stone_set_to_tarren_mill_leads_to_innkeeper_shay(monkeypatch):
    spawns = NS(find=lambda entry, map_id, limit: [NS(position=SHAY)] if entry == 2388 else [])
    state = NS(hearth=NS(bind_name='Tarren Mill', bind_map_id=None))
    entry, inn = hearth_travel.bound_anchor(state, NS(map_id=0, position=CAMP), {}, spawns)
    assert (entry, inn) == (2388, SHAY)
    # The walk out of the camp was put at 489 seconds.
    monkeypatch.setattr(hearth_travel, 'quickest_seconds',
                        lambda nav, map_id, a, b, **k: 489. if a == CAMP else 5.)
    assert hearth_travel.travel_saving(None, 0, CAMP, inn, DARTHALIA) > hearth_travel.MIN_SAVING_SECONDS


def test_stopped_in_the_same_place_again_and_again_he_leaves_by_the_stone(monkeypatch):
    """Live 20261226-031719: half an hour in Ambermill, the stone ready the whole time."""
    here, vendor, rides, said = Vec3(-124.7, 811.1, 66.), Vec3(549.6, 1603., 128.6), [], []
    spot = {'at': here}
    state = NS(hearth=NS(bind_name='Tarren Mill', bind_map_id=None, cooldown_remaining=0), truncated=False,
               player=NS(guid='me', dead=False, in_combat=False))
    monkeypatch.setattr(hearth_travel, 'stone_slot', lambda s: (0, 3))
    monkeypatch.setattr(hearth_travel, 'travel_saving', lambda *a, **k: -334.)
    monkeypatch.setattr(hearth_travel, 'flight_instead', lambda s, w, d, **k: (s, w))

    def ride(**kw):
        rides.append(kw['dest'])
        spot['at'] = SHAY
        return state
    monkeypatch.setattr(hearth_travel, 'ride_hearthstone', ride)
    memory = {}
    driver = NS(hearth_memory=memory, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    go = lambda: hearth_travel.quickest_way(
        state, NS(map_id=0, position=spot['at']), vendor, capture=lambda: state, driver=driver, nav=None, pid=1,
        spawns=NS(find=lambda entry, m, n: [NS(position=SHAY)] if entry == 2388 else []),
        world_position=lambda s: (1, NS(map_id=0, position=spot['at'])), log=said.append)
    memory['stuck_cycles'] = hearth_travel.STUCK_CYCLES - 1
    assert go()[1].position == here and not rides
    memory['stuck_cycles'] = hearth_travel.STUCK_CYCLES
    assert go()[1].position == SHAY and rides == [SHAY] and '4 cycles stopped here' in said[-1]
    memory['stuck_cycles'] = 9           # he is at the inn: nothing to leave
    go()
    assert len(rides) == 1


def test_a_new_goal_is_tried_on_foot_before_the_stone():
    """Live 20261229-221338: no way to one chest, four times; Arnak, 315 yards off, began with the Hearthstone."""
    memory, chest, arnak = {'stuck_cycles': 3}, Vec3(-4922., -1832., 81.), Vec3(-4754., -2109., 83.)
    assert not hearth_travel.tried_before(memory, chest)
    memory['stuck_cycles'] = 4
    assert hearth_travel.tried_before(memory, chest) and not hearth_travel.tried_before(memory, arnak)
    assert not hearth_travel.tried_before(memory, arnak)        # the same trip, after a fight on the way
    memory['stuck_cycles'] = 5
    assert hearth_travel.tried_before(memory, arnak)
    memory.pop('stuck_cycles')
    assert not hearth_travel.tried_before(memory, chest)        # he got something done since
