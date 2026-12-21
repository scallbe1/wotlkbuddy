"""Live 20261220-022244: the camp check named the slave to pull first, then
the quest pull was rejected and he walked away from Ivar the Foul."""
from time import monotonic
from types import SimpleNamespace as NS

from wotlkbuddy.questing import hunt_engagement as H
from wotlkbuddy.questing.encounter import PullPlan


def setup(monkeypatch, in_range=True):
    pulled = []
    monkeypatch.setattr('wotlkbuddy.questing.threat_scan.verified_ranged_target',
                        lambda target, entry: in_range)
    monkeypatch.setattr('wotlkbuddy.questing.threat_scan.execute_preemptive_pull',
                        lambda s, guid, entry, **kw: pulled.append(guid) or 'after')
    state = NS(player=NS(in_combat=False, target_guid='ivar'), combat_target=NS())

    def acquire(s, guid, entry):
        s.player.target_guid = guid
        return s
    driver = NS(awareness=NS(acquire=acquire), isolation_choice=('slave', 1866, monotonic()))
    return state, driver, pulled


def run(state, driver, plan, logs):
    return H.clear_named_guard(state, plan, 'ivar', driver=driver, fresh=lambda s: s,
                               defend=lambda s: s, blocked=set(), log=logs.append)


def test_the_named_guard_is_pulled_instead_of_rejecting_the_quest_target(monkeypatch):
    state, driver, pulled = setup(monkeypatch)
    logs = []
    plan = PullPlan(False, (), 'isolation: 4 would fight, max 3')
    assert run(state, driver, plan, logs) == 'after'
    assert pulled == ['slave'] and 'Clearing the camp first' in logs[-1]
    assert driver.isolation_choice is None


def test_other_refusals_and_unreachable_guards_fall_back(monkeypatch):
    state, driver, pulled = setup(monkeypatch)
    assert run(state, driver, PullPlan(False, (), 'elite nearby'), []) is None
    # Live 20261220-040351: a slave that cannot be selected is no reason to
    # reject the quest pull and walk off; he looks again from where he stands.
    state, driver, pulled = setup(monkeypatch, in_range=False)
    logs = []
    assert run(state, driver, PullPlan(False, (), 'isolation: 4 would fight, max 3'), logs) is state
    assert pulled == [] and 'looking again from here' in logs[-1]


def test_a_same_name_enemy_that_does_get_selected_stands_in(monkeypatch):
    from wotlkbuddy.questing.fight_verdict import Verdict
    state, driver, pulled = setup(monkeypatch)
    other = NS(guid='other', entry=1866, name='Ravenclaw Slave')
    driver.awareness.acquire = lambda s, guid, entry: (setattr(s.player, 'target_guid', 'other') or s)
    driver.awareness.survey = lambda s, where, probe=False: (s, [other], ())
    driver.rest_location = lambda: (state, NS(position=None, map_id=0))
    monkeypatch.setattr('wotlkbuddy.questing.fight_verdict.decide',
                        lambda *a, **kw: Verdict('take', (other,), 'Ravenclaw Slave L12 (1 of at most 2)'))
    logs = []
    assert run(state, driver, PullPlan(False, (), 'isolation: 4 would fight, max 3'), logs) == 'after'
    assert pulled == ['other'] and 'cannot be selected' in logs[-2]


def test_he_turns_to_the_named_guard_before_the_opener(monkeypatch):
    # Live 20261221-160137: four openers on the named Plague Weaver failed
    # 'Target needs to be in front of you'; he was still facing the Savage.
    state, driver, pulled = setup(monkeypatch)
    turned = []
    driver.face_combat_target = lambda s: turned.append(s.player.target_guid) or s
    plan = PullPlan(False, (), 'isolation: 4 would fight, max 3')
    assert run(state, driver, plan, []) == 'after'
    assert turned == ['slave'] and pulled == ['slave']
