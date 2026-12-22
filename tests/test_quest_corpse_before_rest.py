"""The operator: loot a named mob's body before doing anything else (live 20261220-043231:
Ivar the Foul died, the next cycle ate and drank first, and the head despawned)."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.encounter_loot import quest_corpse, quest_loot_pending
from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.questing.safe_rest import before_meal


def driver():
    d = KeyboardQuestInput.__new__(KeyboardQuestInput)
    d.defeated_corpses, d.finished_corpses, d.seen_kill_events = {}, set(), set()
    d.active_quest_entries = (1971,)
    return d


def test_the_kill_is_marked_as_the_quest_corpse_and_keeps_its_mark():
    d = driver()
    d.sync_kills(NS(recent_kills=((1, '0xF1300007B300346A', 'Ivar the Foul'),
                                  (2, '0xF13000074A00346C', 'Ravenclaw Slave'))))
    d.active_quest_entries = ()          # the hunt that set it has ended
    assert quest_corpse(d, '0xF1300007B300346A', 1971)
    assert not quest_corpse(d, '0xF13000074A00346C', 1866)
    assert quest_loot_pending(d)


def test_the_meal_waits_until_the_quest_corpse_is_looted():
    d = driver()
    d.sync_kills(NS(recent_kills=((1, '0xF1300007B300346A', 'Ivar the Foul'),)))
    order = []
    d.drain_encounter_loot = lambda s: order.append('loot') or d.defeated_corpses.clear()
    d.withdraw_before_rest = lambda s: order.append('withdraw')
    low = NS(player=NS(in_combat=False, dead=False, health=124, max_health=317),
             resources=NS(mana=399, max_mana=885), recent_kills=())
    before_meal(low, d, .9, .9, lambda: low)
    assert order == ['loot', 'withdraw']
    order.clear()
    before_meal(low, d, .9, .9, lambda: low)
    assert order == ['withdraw']           # nothing left to loot
