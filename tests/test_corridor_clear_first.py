"""Live 20261220-122215: 'clear Grimson the Pale first' was taken as a refusal on the walk."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import threat_scan
from wotlkbuddy.questing.encounter import PullPlan


def run(monkeypatch, plan, cleared):
    monkeypatch.setattr('wotlkbuddy.questing.ranged_spacing.make_range', lambda s, *a: s)
    monkeypatch.setattr(threat_scan, 'assess_corridor_pull', lambda d, a, s: (s, plan))
    monkeypatch.setattr(threat_scan, 'recover_rejected_corridor', lambda s, p, **k: (s, p, False))
    calls = []
    def clear(state, plan, guid, **kw):
        calls.append(guid)
        return cleared
    monkeypatch.setattr('wotlkbuddy.questing.hunt_engagement.clear_named_guard', clear)
    state = NS(player=NS(in_combat=False, target_guid='darksoul', health=317, max_health=317),
               resources=NS(mana=885, max_mana=885), combat_target=NS(entry_id=1782))
    finished = []
    driver = NS(assess_pull=lambda *a: None)
    result = threat_scan.assess_and_execute_corridor_pull(
        state, 'darksoul', 1782, driver=driver, guard=lambda s: None, fresh=lambda s, *a: s,
        defend=lambda s: s, finish=lambda s: finished.append(s) or s, log=print, blocked=set(),
        awareness=NS(), enemies=(), candidates=[(20., 'darksoul', 1782)], blocked_nearby=[],
        pack_positions=[Vec3(0, 0, 0)], corridor_count=1, crowd_limit=2,
        player_position=NS(position=Vec3(0, 0, 0)), path_ahead=[], target_position=lambda s: None)
    return result, calls, finished


def test_a_clear_first_verdict_pulls_the_named_enemy_and_keeps_the_route(monkeypatch):
    plan = PullPlan(False, (), 'isolation: fight check: 3 would come (at most 2): ...; '
                               'clear Grimson the Pale L15 first (1 in that fight)')
    after = NS(player=NS(in_combat=False))
    result, calls, finished = run(monkeypatch, plan, after)
    assert calls == ['darksoul'] and finished == [after] and result is after


def test_a_real_refusal_still_refuses(monkeypatch):
    from wotlkbuddy.live.control import LiveControlError
    plan = PullPlan(False, (), 'fight check: 3 would come (at most 2); nothing here can be pulled on its own')
    with pytest.raises(LiveControlError, match='Unsafe encounter'):
        run(monkeypatch, plan, None)
