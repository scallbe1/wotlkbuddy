"""The operator: 'this takes too long' -- five seconds from the last Fire Blast to walking on."""
from types import SimpleNamespace as NS

from wotlkbuddy.live import resume_pace
from wotlkbuddy.questing.post_encounter import finish_encounter


def test_moving_again_names_where_the_time_after_a_fight_went():
    clock = [100.]
    now = lambda: clock[0]
    resume_pace.fight_over(now=now)
    def loot(state):
        clock[0] += 1.3
        return state
    resume_pace.timed('looting', loot, now=now)(None)
    clock[0] += 2.7
    logs = []
    resume_pace.moving_again(logs.append, now=now)
    assert logs == ['Moving again 4.0s after the fight ended: looting 1.3s, other 2.7s']
    resume_pace.moving_again(logs.append, now=now)        # said once per fight
    assert len(logs) == 1


def test_a_quick_kill_with_its_corpse_looted_checks_corpses_and_rest_once():
    calls = []
    safe = NS(truncated=False, player=NS(dead=False, in_combat=False, health=290, max_health=292),
              resources=NS(mana=800, max_mana=955))
    driver = NS(defeated_corpses={}, finished_corpses=set(), looting_encounter=False,
                drain_encounter_loot=lambda s: calls.append('drain') or s,
                loot_nearby_corpses=lambda s: calls.append('loot') or s)
    finish_encounter(safe, recover=lambda s: calls.append('recover') or s,
                     defend=lambda s: s, driver=driver, log=lambda _: None)
    assert calls.count('drain') == 0 and calls.count('recover') == 1
    driver.defeated_corpses = {'0xA': (1765, 'Worg')}
    calls.clear()
    finish_encounter(safe, recover=lambda s: calls.append('recover') or s,
                     defend=lambda s: s, driver=driver, log=lambda _: None)
    assert calls.count('drain') == 2 and calls.count('recover') == 2
