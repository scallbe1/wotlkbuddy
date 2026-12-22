"""Tab fell on a bear standing with two apprentices; the 'alternate' pull
brought all three. An alternate target must be alone."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.threat_scan import acquire_corridor_target, alternate_company


def mob(guid, entry, x, y):
    return NS(guid=guid, entry=entry, position=Vec3(x, y, 0))


BEAR = mob('bear', 1797, 0, 0)
APPRENTICES = (mob('a1', 1867, 8, 6), mob('a2', 1867, -5, 12))


def _acquire(enemies):
    state = NS(player=NS(target_guid='bear', in_combat=False), combat_target=NS(entry_id=1797))
    awareness = NS(acquire=lambda s, guid, entry: state)
    sent = []
    driver = NS(chat=sent.append)
    out = acquire_corridor_target(state, 'a1', 1867, awareness=awareness,
                                  candidates=[(25, 'a1', 1867), (30, 'bear', 1797)],
                                  driver=driver, fresh=lambda s: s, max_targets=4, pack_positions=[],
                                  log=lambda m: None, remember_failure=False, enemies=enemies)
    return out, sent


def test_an_alternate_standing_with_others_is_not_pulled():
    assert alternate_company('bear', (BEAR, *APPRENTICES)) == 2
    with pytest.raises(LiveControlError):
        _acquire((BEAR, *APPRENTICES))


def test_an_isolated_alternate_is_still_used():
    far = (mob('a1', 1867, 60, 0), mob('a2', 1867, 70, 10))
    (state, guid, entry), sent = _acquire((BEAR, *far))
    assert (guid, entry) == ('bear', 1797) and not sent


def _acquire_with_memo(enemies):
    """Same refusal, with the hazard memo the Detour planners read."""
    state = NS(player=NS(target_guid='bear', in_combat=False), combat_target=NS(entry_id=1797))
    awareness = NS(acquire=lambda s, guid, entry: state)
    driver = NS(chat=lambda m: None, dangerous_hunt_positions=[])
    logs = []
    with pytest.raises(LiveControlError):
        acquire_corridor_target(state, 'a1', 1867, awareness=awareness,
                                candidates=[(25, 'a1', 1867), (30, 'bear', 1797)],
                                driver=driver, fresh=lambda s: s, max_targets=4,
                                pack_positions=[], log=logs.append,
                                remember_failure=False, enemies=enemies)
    return driver, logs


def test_a_refused_group_is_recorded_so_the_next_route_goes_around_it():
    """Live 20261217-041231: a Scarlet zealot with two friars behind Captain
    Vachon, un-pullable and not the objective. He was offered the same approach
    into the same pack until the session stopped."""
    from wotlkbuddy.questing.threat_scan import refused_group_positions
    driver, logs = _acquire_with_memo((BEAR, *APPRENTICES))
    assert len(driver.dangerous_hunt_positions) == 3
    assert any('planning around 3 of them' in m for m in logs)
    assert refused_group_positions('missing', (BEAR,)) == ()
    far = (mob('a1', 1867, 60, 0), mob('a2', 1867, 70, 10))
    assert refused_group_positions('a1', far) == tuple(m.position for m in far)


def test_an_isolated_alternate_records_no_hazard():
    state = NS(player=NS(target_guid='bear', in_combat=False), combat_target=NS(entry_id=1797))
    awareness = NS(acquire=lambda s, guid, entry: state)
    driver = NS(chat=lambda m: None, dangerous_hunt_positions=[])
    far = (mob('a1', 1867, 60, 0), mob('a2', 1867, 70, 10))
    acquire_corridor_target(state, 'a1', 1867, awareness=awareness,
                            candidates=[(25, 'a1', 1867), (30, 'bear', 1797)],
                            driver=driver, fresh=lambda s: s, max_targets=4,
                            pack_positions=[], log=lambda m: None,
                            remember_failure=False, enemies=(BEAR, *far))
    assert driver.dangerous_hunt_positions == []


def _guard(entry, x, level=11, health=150, classification='normal'):
    return NS(guid=f'0xF1300006{entry:02d}0000001', entry=entry, name='guard',
              position=Vec3(x, 0.0, 34.0), level=level, classification=classification,
              health=health, max_health=health)


def test_two_guards_at_his_level_are_not_memoed_as_a_route_obstacle():
    """The operator: target more enemies and pull them. A refused pair used to be
    remembered as a hazard, so the planner routed around the very fight the
    encounter budget already allows (live 20261217-144900: nine replans, no
    close, and the pull assessment never ran)."""
    from wotlkbuddy.questing.threat_scan import group_is_fightable
    healthy = NS(player=NS(in_combat=False, dead=False, level=11, health=192, max_health=192),
                 resources=NS(mana=520, max_mana=520))
    pair = (_guard(1537, 0.0), _guard(1538, 6.0))
    assert group_is_fightable(healthy, pair)
    assert not group_is_fightable(healthy, (_guard(1537, 0.0), _guard(1538, 6.0, level=14)))
    assert not group_is_fightable(healthy, (_guard(1537, 0.0), _guard(1538, 6.0, classification='elite')))
    assert not group_is_fightable(
        NS(player=NS(in_combat=False, dead=False, level=11, health=120, max_health=192),
           resources=NS(mana=520, max_mana=520)), pair)
    assert not group_is_fightable(healthy, (_guard(1537, 0.0),))


def test_a_scanned_pair_without_max_health_is_judged_on_its_health():
    # Live 20261217-225038: encounter.Enemy carries 'health' only, and the
    # refused-group check crashed the run with AttributeError 'max_health'.
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy
    from wotlkbuddy.questing.threat_scan import group_is_fightable
    healthy = NS(player=NS(in_combat=False, dead=False, level=12, health=207, max_health=207),
                 resources=NS(mana=555, max_mana=555))
    pair = (Enemy('a', 1537, 'Scarlet Zealot', Vec3(0, 0, 0), 9, 'normal', 176),
            Enemy('b', 1538, 'Scarlet Friar', Vec3(5, 0, 0), 9, 'normal', 166))
    assert group_is_fightable(healthy, pair)
