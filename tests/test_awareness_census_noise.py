"""A repeated census is noise.

Live Arlan 20261217-020620: 136 of 1,108 log lines (12%) were
'Object awareness: 5 nearby objects, 1 confirmed hostile, ...' restating the
same scene, and the operator could not see the problem behind it. The 15-second
heartbeat existed but any nearby creature skipped it entirely.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.awareness import ObjectAwareness


def mob(guid, entry, *, reaction=None, faction=None):
    return NS(guid=guid, entry=entry, name='Rotting Dead', level=10,
              classification='normal', health=100, max_health=100,
              position=Vec3(entry / 100, 4., 0.), dead=False, attackable=True,
              reaction=reaction, faction=faction, family=None, creature_type='')


def state():
    return NS(truncated=False, frame_time=0.0,
              player=NS(guid='mage', race='Undead', level=10, health=177,
                        max_health=177, target_guid=None, target_name='',
                        in_combat=False, dead=False, casting=False,
                        spell_ready=False, active_target=''),
              combat_target=None)


def awareness(rows, notes):
    driver = NS(elevator=None, descriptors={},
                emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True, press=lambda *a, **k: None,
                release=lambda *a, **k: None, cast_slot=lambda *a, **k: True)
    return ObjectAwareness(read=lambda current, position: list(rows),
                           capture=lambda *a, **k: None, driver=driver,
                           log=notes.append)


def test_the_same_census_is_only_reported_once():
    notes = []
    watcher = awareness([mob('a', 1525), mob('b', 1520)], notes)
    for _ in range(8):
        watcher.survey(state(), NS(map_id=0, position=Vec3(0., 0., 0.)))
    census = [n for n in notes if n.startswith('Object awareness')]
    assert len(census) == 1, census


def test_a_changed_census_is_reported_immediately():
    notes = []
    rows = [mob('a', 1525), mob('b', 1520)]
    watcher = awareness(rows, notes)
    origin = NS(map_id=0, position=Vec3(0., 0., 0.))
    watcher.survey(state(), origin)
    rows.append(mob('c', 1547))
    watcher.survey(state(), origin)
    census = [n for n in notes if n.startswith('Object awareness')]
    assert len(census) == 2, census
    assert '3 unclassified' in census[-1], census[-1]
