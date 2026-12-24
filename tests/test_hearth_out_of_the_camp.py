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
