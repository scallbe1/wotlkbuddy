"""Live 20261228-044200: full bags at the far end of the trip, with two merchants at the start of it."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import merchant, session_inventory as S
from wotlkbuddy.questing.gameobject_quests import clock_per_leg


@pytest.mark.parametrize('free,worth,sold', [(4, 2719, True), (14, 2719, False), (4, 0, False), (4, None, False)])
def test_he_sells_next_door_when_little_room_is_left(monkeypatch, free, worth, sold):
    calls = []
    monkeypatch.setattr(S, 'SOLD_IN_PASSING', [-1e9])
    monkeypatch.setattr(merchant, 'estimated_vendor_copper', lambda *_: worth)
    monkeypatch.setattr(S, 'free_bag_space', lambda **kw: calls.append(kw['local_only']) or NS())
    state = NS(truncated=False, player=NS(dead=False, in_combat=False), resources=NS(free_bag_slots=free))
    me = NS(record_sale=lambda sale: sale)
    where = dict(profile=None, profiles_root='', pid=1, cap=lambda: state, driver=None, nav=None, db=None, log=None)
    for at in (1000., 1010.):       # and not again at every cycle
        S.SessionInventory.sell_in_passing(me, now=lambda: at, **where)
    assert calls == ([True] if sold else [])


def test_new_ground_restarts_the_clock_of_the_whole_objective():
    time, begun = [0.], [0.]
    leg, started = clock_per_leg(lambda: time[0], begun), 0.
    for i in range(20):             # 8000 yards, twenty minutes
        time[0] += 60.
        started = leg(Vec3(400.*i, 0, 0), started)
        assert time[0]-begun[0] <= 60. and started == begun[0]
    for _ in range(5):
        time[0] += 60.
        leg(Vec3(7600., 5, 0), started)
    assert time[0]-begun[0] == 300.


def test_ratchet_has_merchants_and_astranaar_none_for_him():
    from wotlkbuddy.questing.npc_catalog import nearby_service_npcs
    from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase
    root = Path(__file__).resolve().parents[1]
    if not (root/'datadb/CreatureSpawns.db').is_file():
        pytest.skip('spawn database not present')
    profile = NS(vendors=(), source_path=None)
    with CreatureSpawnDatabase(root/'datadb/CreatureSpawns.db') as db:
        def near(place, race):
            return nearby_service_npcs(profile=profile, spawns=db, origin=place, map_id=1, role='merchant',
                                       radius=120, race=race)
        assert near(Vec3(-1000., -3700., 10.), 'Scourge')
        assert not near(Vec3(2750., -420., 111.), 'Scourge') and near(Vec3(2750., -420., 111.), 'NightElf')
