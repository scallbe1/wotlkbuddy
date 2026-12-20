"""Live 20261220-221759: corpses despawned while he rested, swept the cursor or walked."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import encounter_loot
from wotlkbuddy.questing.encounter_loot import corpse_seconds_left, loot_candidates

APPRENTICE = 1867          # Dalaran Apprentice, a normal creature: 60 s corpse


def driver(died_ago, now=1000.):
    return NS(defeated_corpses={'0xC': (APPRENTICE, 'Dalaran Apprentice')},
              corpse_died_at={'0xC': now - died_ago}, finished_corpses=set(),
              loot_threats=None, quest_corpses=set(), active_quest_entries=())


def candidates(d, distance, now=1000.):
    logs = []
    where = NS(position=Vec3(0, 0, 0), z=0., map_id=0)
    got = loot_candidates(NS(player=NS(health=300, max_health=300), resources=NS(mana=900, max_mana=900)), where, driver=d,
                          corpse_position=lambda s, cg: Vec3(distance, 0, 0), retry_after={},
                          attempted=set(), deferred=set(), nearby_only=False,
                          now=lambda: now, log=logs.append)
    return got, logs


def test_a_normal_corpse_lasts_a_minute_and_an_unknown_one_five(monkeypatch):
    monkeypatch.setattr(encounter_loot, 'monotonic', lambda: 1000.)
    d = driver(20)
    assert corpse_seconds_left(d, '0xC', APPRENTICE, now=lambda: 1000.) == 40.
    assert corpse_seconds_left(d, '0xC', 99999999, now=lambda: 1000.) == 280.
    assert corpse_seconds_left(NS(), '0xC', APPRENTICE) == float('inf')


def test_a_corpse_that_despawns_before_he_gets_there_is_not_walked_to(monkeypatch):
    monkeypatch.setattr(encounter_loot, 'monotonic', lambda: 1000.)
    got, logs = candidates(driver(53), 29.5)           # 7 s left, about 9 s to reach and loot
    assert got == [] and 'despawns in 7s' in logs[-1]
    got, _ = candidates(driver(20), 29.5)              # 40 s left: walk to it
    assert [c[1] for c in got] == ['0xC']


def test_a_despawned_corpse_is_dropped_without_looking_for_it(monkeypatch):
    monkeypatch.setattr(encounter_loot, 'monotonic', lambda: 1000.)
    d = driver(70)
    looked = []
    where = NS(position=Vec3(0, 0, 0), z=0., map_id=0)
    logs = []
    got = loot_candidates(NS(player=NS(health=300, max_health=300), resources=NS(mana=900, max_mana=900)), where, driver=d,
                          corpse_position=lambda s, cg: looked.append(cg) or Vec3(3, 0, 0),
                          retry_after={}, attempted=set(), deferred=set(), nearby_only=False,
                          now=lambda: 1000., log=logs.append)
    assert got == [] and looked == [] and 'despawned by now' in logs[-1]
    assert '0xC' not in d.defeated_corpses
