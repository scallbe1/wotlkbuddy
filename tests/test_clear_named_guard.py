"""Live 20261220-022244: the camp check named the slave to pull first, then
the quest pull was rejected and he walked away from Ivar the Foul."""
from time import monotonic
from types import SimpleNamespace as NS

from wotlkbuddy.questing import hunt_engagement as H, isolation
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
    # reject the quest pull and walk off; the next check plans without it.
    state, driver, pulled = setup(monkeypatch, in_range=False)
    logs = []
    assert run(state, driver, PullPlan(False, (), 'isolation: 4 would fight, max 3'), logs) is state
    assert pulled == [] and 'planning without it' in logs[-1]
    assert isolation.set_aside(driver, 'slave') and driver.isolation_choice is None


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


def test_he_turns_to_a_guard_he_cannot_select_and_tabs(monkeypatch):
    # Live 20261224-173116: '/target Hillsbrad Farmhand' gave the one beside
    # Farmer Getz 25 times; the one he wanted stood off to the side.
    from math import pi
    from wotlkbuddy.game.types import Vec3
    state, driver, pulled = setup(monkeypatch)
    monkeypatch.setattr('wotlkbuddy.questing.threat_scan.verified_ranged_target', lambda *_: True)
    state.player.guid, state.player.dead = 'me', False
    me = NS(position=Vec3(0, 0, 0), x=0., y=0., facing_rad=0., map_id=0)
    farmhand = NS(guid='slave', entry=1866, name='Farmhand', position=Vec3(0, 20, 0))
    monkeypatch.setattr(H, 'same_name_stand_in', lambda s, *a, **kw: (s, None))

    class Keys:
        def key_down(self, scan):
            me.facing_rad = pi / 2

        def key_up(self, scan):
            pass
    keys = Keys()
    driver.keyboard, driver.rest_location = keys, lambda: (state, me)
    driver.emergency_stop_requested, driver.wow_is_foreground = lambda: False, lambda: True
    # The client picks the enemy in front of him, by Tab only.
    driver.chat = lambda _: setattr(state.player, 'target_guid', 'slave' if me.facing_rad else 'getz')
    driver.awareness = NS(acquire=lambda s, g, e: setattr(s.player, 'target_guid', 'beside getz') or s,
                          survey=lambda s, where, probe=False: (s, [farmhand], ()), _fresh=lambda s: s, names={})
    from wotlkbuddy.live import face_point
    monkeypatch.setitem(face_point._TURN_CALIBRATIONS, keys, ('me', 0, 1, 3.))
    logs = []
    assert run(state, driver, PullPlan(False, (), 'isolation: 2 would come'), logs) == 'after'
    assert pulled == ['slave'] and any('turning to Farmhand' in line for line in logs)


def test_the_next_plan_leaves_out_the_one_he_could_not_select(monkeypatch):
    from wotlkbuddy.game.types import Vec3
    here = Vec3(0, 0, 0)
    near, far = (NS(guid=g, entry=2360, name='Farmhand', level=22, health=574, max_health=574, position=Vec3(x, y, 0),
                    classification='normal', faction_template=1) for g, x, y in (('near', 20, 0), ('far', 0, 28)))
    player, driver = NS(level=23, health=412, max_health=412), NS()
    pick = lambda: isolation.isolated_choice((near, far), here, player=player, driver=driver, map_id=None)
    assert pick().chosen.guid == 'near'
    isolation.cannot_select(driver, 'near')
    assert pick().chosen.guid == 'far'
    isolation.cannot_select(driver, 'far')
    assert pick() is None
    assert not isolation.set_aside(driver, 'near', now=lambda: monotonic() + isolation.SET_ASIDE_SECONDS + 1)
