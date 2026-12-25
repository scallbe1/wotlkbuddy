"""Live 20261219-013549: camera sweeps every step, rest walks after easy fights, stalls at an unseen pick."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.awareness import MISS_RETRY, note_miss, retry_due
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.patrol_hold import camp_levels, require_camp_pull


def test_a_guid_that_could_not_be_selected_is_not_tabbed_for_again_for_a_while():
    logs = []
    aw = NS(log=logs.append)
    assert retry_due(aw, 'g', 0.)
    note_miss(aw, 'g', 0.)
    assert not retry_due(aw, 'g', 10.) and not retry_due(aw, 'g', 20.)
    assert len(logs) == 1 and 'no Tab cycle' in logs[0]
    assert retry_due(aw, 'g', MISS_RETRY) and retry_due(aw, 'other', 10.)


def mob(level, entry=1534):
    return NS(level=level, entry=entry)


def test_rest_levels_follow_the_threat():
    me = NS(level=14)
    n = lambda lvl, entry=1534: NS(level=lvl, entry=entry, classification='normal')
    assert camp_levels(me, [n(9), n(10), n(11)]) == (.75, .65)     # three clearly weaker
    assert camp_levels(me, [n(10)]) == (.60, .30)                  # one clearly weaker (demo 20261221-125252)
    assert camp_levels(me, [n(10), n(12)]) == (.90, .80)           # one near his level
    assert camp_levels(me, [n(10, entry=1538), n(10)]) == (.60, .45)  # two each 3+ below
    assert camp_levels(me, [NS(level=None, entry=1534)]) == (.80, .65)  # unknown level


def enemy(x, z=84.):
    return Enemy(f'e{x}', 1534, 'Wailing Ancestor', Vec3(x, 0., z), None, 'normal', 198)


def test_unopened_pick_takes_the_next_step_only_when_it_is_outside_every_reach():
    logs = []
    d = NS(camp_pull_pending='g', camp_pull_step=(Vec3(0., 0., 84.), (enemy(25.), enemy(30.))))
    state = NS(recent_kills=(), player=NS(level=14, health=247, max_health=247))
    assert require_camp_pull(d, state, logs.append) is state
    assert 'taking the next step to see them' in logs[-1]
    d = NS(camp_pull_pending='g', camp_pull_step=(Vec3(0., 0., 84.), (enemy(10.),)))
    with pytest.raises(LiveControlError, match='camp pull not made'):
        require_camp_pull(d, state, logs.append)


def test_three_clearly_weaker_melee_are_one_fight_but_scarlets_at_melrache_stay_two():
    from wotlkbuddy.questing.isolation import engage_limit
    me14, me13 = NS(level=14), NS(level=13)
    crypt = [NS(level=9, entry=1534, classification='normal'), NS(level=10, entry=1534, classification='normal'),
             NS(level=11, entry=1530, classification='normal')]
    assert engage_limit(me14, crypt) == 3
    scarlets = [NS(level=10, entry=1540, classification='normal')] * 3
    assert engage_limit(me13, scarlets) == 2                      # on average only 3 below
    with_caster = crypt[:2] + [NS(level=9, entry=1539, classification='normal')]
    assert engage_limit(me14, with_caster) == 2


def test_a_named_target_with_nobody_near_is_pulled_alone_despite_wanderers_far_off():
    from time import monotonic
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.encounter import Enemy
    from wotlkbuddy.questing.fight_verdict import decide
    dargol = Enemy('d', 1658, 'Captain Dargol', Vec3(3043.6, 646.9, 59.1), 13, 'normal', 300)
    far = Enemy('w', 1534, 'Wailing Ancestor', Vec3(3072., 692., 66.), 10, 'normal', 198)   # next room
    where = NS(position=Vec3(3045., 676., 63.), map_id=0)
    d = NS(guard_routes={}, stationary_guards=set(), camp_sightings={'w': (monotonic() - 30, far.position, True, 6.)})
    state = NS(player=NS(in_combat=False, level=14, health=247, max_health=247),
               resources=NS(mana=600, max_mana=600))
    v = decide(state, dargol, (dargol, far), where, d)
    assert v.kind == 'take' and v.group == (dargol,)
    near = Enemy('r', 1530, 'Rotting Ancestor', Vec3(3047., 650., 59.), 11, 'normal', 222)
    v = decide(state, dargol, (dargol, near), where, d)
    assert v.kind == 'take' and len(v.group) == 2      # a pair at or below his level


def test_an_unopened_pick_with_weaker_enemies_near_the_step_still_steps():
    logs = []
    weak = Enemy('weak', 1534, 'Wailing Ancestor', Vec3(10., 0., 84.), 10, 'normal', 198)
    d = NS(camp_pull_pending='g', camp_pull_step=(Vec3(0., 0., 84.), (weak,)))
    state = NS(recent_kills=(), player=NS(level=14, health=247, max_health=247))
    assert require_camp_pull(d, state, logs.append) is state
    assert 'a fight he would take as a pull' in logs[-1]


def test_resting_among_weaker_enemies_happens_where_he_stands():
    from wotlkbuddy.questing.safe_rest import withdraw_to_rest
    logs = []
    mob = NS(position=Vec3(25., 0., 0.), level=10, entry=1534, classification='normal', health=198)
    d = NS(rest_threats=lambda state, center, radius: [mob])
    state = NS(player=NS(in_combat=False, dead=False, level=14, health=247, max_health=247,
                         race_token='Scourge'), resources=None)
    where = NS(position=Vec3(0., 0., 0.), map_id=0)
    import wotlkbuddy.live.world_position as wp
    old = wp.passive_creature, wp.observed_race_token
    wp.passive_creature, wp.observed_race_token = (lambda m, race_token=None: False), (lambda s: 'Scourge')
    try:
        assert withdraw_to_rest(state, location=lambda: (state, where), driver=d, nav=object(), log=logs.append) is state
    finally:
        wp.passive_creature, wp.observed_race_token = old
    assert 'resting here' in logs[-1]


def test_a_step_is_taken_into_a_fight_he_would_take_as_a_pull():
    from wotlkbuddy.questing.isolation import step_fight_ok
    me = NS(level=14, health=247, max_health=247)
    r = lambda lvl: NS(level=lvl, entry=1530, classification='normal', health=200)
    assert step_fight_ok(me, [r(10), r(11), r(11)])        # three, on average more than 3 below
    assert step_fight_ok(me, [r(11), NS(level=13, entry=1658, classification='normal')])  # Dargol and one
    assert not step_fight_ok(me, [r(11), r(11), r(13)])    # three with one near his level
    assert not step_fight_ok(me, [r(11)] * 4)
    assert not step_fight_ok(me, [NS(level=11, entry=1538, classification='normal')] * 3)  # healers
    assert not step_fight_ok(me, [NS(level=12, entry=1530, classification='elite')])


def test_a_quest_corpse_is_looted_now_and_first_aid_does_not_hold_beside_it():
    from wotlkbuddy.combat.controlled_recovery import wait_first_aid_ready
    from wotlkbuddy.questing.encounter_loot import loot_candidates, quest_loot_pending
    logs = []
    corpse, here = Vec3(10., 0., 66.), Vec3(0., 0., 66.)
    d = NS(defeated_corpses={'dargol': (1658, 'Captain Dargol'), 'rot': (1530, 'Rotting Ancestor')},
           active_quest_entries=(1658,), loot_threats=lambda s, c, r: [Vec3(10., 15., 66.)])
    state = NS(player=NS(health=142, max_health=247, in_combat=False),
               resources=NS(mana=284, max_mana=703), recently_bandaged=True)
    found = loot_candidates(state, NS(position=here, z=66.), driver=d,
                            corpse_position=lambda s, g: corpse, retry_after={}, attempted=set(),
                            deferred=set(), nearby_only=False, now=lambda: 0., log=logs.append)
    assert [c[1] for c in found] == ['dargol']
    assert any('Quest loot: Captain Dargol' in line for line in logs)
    assert any('Loot deferred: Rotting Ancestor' in line for line in logs)
    assert quest_loot_pending(d)
    assert wait_first_aid_ready(state, fresh=None, log=logs.append, driver=d) is state
    assert 'quest corpse is still to be looted' in logs[-1]
