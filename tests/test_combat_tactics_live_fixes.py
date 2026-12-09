"""Fixes from the Silverpine death: stale cages, a Nova vetoed by the mob it
would root, needless out-of-combat bandages, and the run-start town visit."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.class_runtime import finish_exchange
from wotlkbuddy.combat.mage_tactics import retreat_separates_group
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import first_aid


def _state(in_combat):
    return NS(truncated=False, player=NS(in_combat=in_combat, health=300, max_health=347,
                                         target_guid='a', dead=False),
              resources=NS(class_token='NONE'), target_auras=())


def test_combat_end_clears_a_stale_polymorph_cage():
    driver = NS(linked_fight=object())
    finish_exchange(_state(False), driver=driver)
    assert driver.linked_fight is None


def test_cage_survives_while_still_in_combat():
    cage = object()
    driver = NS(linked_fight=cage)
    finish_exchange(_state(True), driver=driver)
    assert driver.linked_fight is cage


def _mob(guid, x, y):
    return NS(guid=guid, position=Vec3(x, y, 0))


def test_planned_nova_ignores_a_second_attacker_beside_us():
    # Two Darksouls in melee: the one at our side will be rooted too.
    driver = NS(linked_fight=None)
    state = _state(True)
    side = _mob('b', 0, 2)
    origin, back = Vec3(0, 0, 0), Vec3(-3, 0, 0)
    assert retreat_separates_group(state, driver, origin, back, (side,), (),
                                   nova_planned=True)


def test_planned_nova_never_backs_into_a_mob_behind_us():
    driver = NS(linked_fight=None)
    state = _state(True)
    behind = _mob('b', -4, 0)
    origin, back = Vec3(0, 0, 0), Vec3(-3, 0, 0)
    assert not retreat_separates_group(state, driver, origin, back, (behind,), (),
                                       nova_planned=True)


def _hurt(food):
    supply = NS(bandage_quantity=3, bandage_bag=0, bandage_slot=5, bandage_item_id=1251,
                food_count=food)
    return NS(mage_supplies=supply, player=NS(health=60, max_health=347))


def test_out_of_combat_eats_instead_of_spending_the_bandage_window():
    commands = []
    first_aid.bandage_if_hurt(_hurt(4), driver=NS(chat=commands.append),
                              log=lambda _: None, fresh=lambda s, d=.6: s)
    assert commands == []


def test_out_of_combat_bandages_when_there_is_no_food():
    commands = []
    first_aid.bandage_if_hurt(_hurt(0), driver=NS(chat=commands.append),
                              log=lambda _: None, fresh=lambda s, d=.6: s)
    assert commands == ['/use 0 5']


def test_run_start_visits_town_once_before_the_first_cycle():
    import argparse
    from wotlkbuddy.questing.session_controller import QuestSession
    modes = []

    def progress(child, **kw):
        modes.append((child.only, getattr(child, '_town_start', False)))
        return {'trained_spells': ()} if child.only == 'train' else {}

    args = argparse.Namespace(max_cycles=1, auto_minutes=5, town_start=True, monitor=0)
    session = QuestSession(args, progress, lambda *a, **k: None, 0.)
    session.time_expired = lambda: False
    session.town_start()
    assert modes == [('train', True)]
    assert args._town_start is False
    assert session.steps[0]['action'] == 'town_start'
