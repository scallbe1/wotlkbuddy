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


def _session(progress, **extra):
    import argparse
    from wotlkbuddy.questing.session_controller import QuestSession
    args = argparse.Namespace(max_cycles=1, auto_minutes=5, town_start=True, monitor=0, **extra)
    session = QuestSession(args, progress, lambda *a, **k: None, 0.)
    session.time_expired = lambda: False
    return session, args


def test_run_start_visits_town_once_before_the_first_cycle():
    modes = []

    def progress(child, **kw):
        modes.append((child.only, getattr(child, '_town_start', False)))
        return {'trained_spells': ()} if child.only == 'train' else {}

    session, args = _session(progress)
    assert session.town_start() is True
    assert modes == [('train', True)]
    assert args._town_start is False
    assert session.steps[0]['action'] == 'town_start'


def test_a_fight_on_the_way_retries_the_town_visit_instead_of_skipping_training():
    from wotlkbuddy.live.control import LiveControlError
    calls = []

    def progress(child, **kw):
        calls.append(child.only)
        if len(calls) == 1:
            raise LiveControlError('NPC visit to Edwin Harly stopped: Two Fireballs failed')
        return {'trained_spells': (5144,)}

    session, _ = _session(progress)
    while session.town_start_pending():
        session.town_start_done = session.town_start()
    assert calls == ['train', 'train']
    assert session.steps[-1]['trained_spells'] == (5144,)


def test_town_visit_gives_up_after_three_attempts():
    from wotlkbuddy.live.control import LiveControlError

    def progress(child, **kw):
        raise LiveControlError('blocked')

    session, _ = _session(progress)
    while session.town_start_pending():
        session.town_start_done = session.town_start()
    assert session.town_start_attempts == 3


def test_missed_even_level_training_is_owed():
    from wotlkbuddy.questing.session_training import missed_trainer_level
    goal = NS(level=14, pending=False)
    assert missed_trainer_level(17, goal) == 16
    assert missed_trainer_level(15, goal) is None
    assert missed_trainer_level(16, NS(level=16, pending=False)) is None


def test_bates_bind_matches_the_sepulcher():
    from wotlkbuddy.questing.hearth import bind_matches_inn
    assert bind_matches_inn(NS(bind_name='The Sepulcher'), 6739)


def test_expired_focus_grace_answers_at_once_afterwards():
    from wotlkbuddy.live.control import wait_for_foreground
    clock, logs, memory = [0.], [], {}

    def wait():
        return wait_for_foreground(lambda: False, stop=lambda: False, release=lambda: None,
                                   restore=lambda: None, log=logs.append, memory=memory,
                                   now=lambda: clock[0],
                                   sleep=lambda d: clock.__setitem__(0, clock[0] + d))
    assert not wait()
    spent, lines = clock[0], len(logs)
    assert not wait() and clock[0] == spent and len(logs) == lines


def test_seasonal_event_vendors_are_never_service_destinations():
    from wotlkbuddy.questing.npc_catalog import seasonal_npc_entries
    assert 35341 in seasonal_npc_entries()  # Bountiful Barrel, Pilgrim's Bounty


def _gray(level, health, cls='normal'):
    return NS(level=level, health=health, classification=cls)


def test_two_gray_darkhounds_do_not_need_a_full_mana_bar():
    from wotlkbuddy.questing.encounter import trivial_pack
    from wotlkbuddy.questing.fight_verdict import needs
    player = NS(level=17, max_health=347)
    assert trivial_pack(player, (_gray(7, 137), _gray(7, 137)))
    assert needs(player, (_gray(7, 137), _gray(7, 137)))[1] <= .62  # the live 528/850 mana


def test_green_mobs_are_not_trivial():
    from wotlkbuddy.questing.encounter import trivial_pack
    player = NS(level=17, max_health=347)
    assert not trivial_pack(player, (_gray(13, 273), _gray(7, 137)))


def test_one_weaker_bear_is_worth_fighting_at_59_percent_mana():
    from wotlkbuddy.questing.encounter import weaker_pack
    from wotlkbuddy.questing.fight_verdict import needs
    player = NS(level=17, max_health=347)
    assert weaker_pack(player, (_gray(13, 328),))
    assert needs(player, (_gray(13, 328),))[1] <= 501 / 850


def test_even_level_or_three_mobs_are_not_weaker_packs():
    from wotlkbuddy.questing.encounter import weaker_pack
    player = NS(level=17, max_health=347)
    assert not weaker_pack(player, (_gray(15, 300),))
    assert not weaker_pack(player, (_gray(12, 200),) * 3)


def test_a_trainer_export_that_stops_at_level_4_filters_nothing(tmp_path):
    from wotlkbuddy.questing.trainer_eligibility import eligible_trainers
    (tmp_path / 'MageTrainerSpells.local.tsv').write_text(
        'entry\tspell\trequired_level\n2128\t1459\t1\n2128\t116\t4\n', encoding='utf-8')
    db = NS(path=str(tmp_path / 'CreatureSpawns.db'))
    state = NS(player=NS(level=17, guid='g'), action_spells=(), resources=None)
    goal = NS(level=14, pending=False)
    trainer = NS(entry=2128)
    assert eligible_trainers((trainer,), db, state, goal, NS()) == (trainer,)


def _pack_state(mana=630):
    return NS(player=NS(level=17, health=347, max_health=347),
              resources=NS(mana=mana, max_mana=850))


def test_three_dalaran_apprentices_are_never_forced_open():
    from wotlkbuddy.questing.encounter import pack_is_winnable
    apprentices = tuple(NS(entry=1867, classification='normal', level=14) for _ in range(3))
    assert not pack_is_winnable(_pack_state(), apprentices)
    assert not pack_is_winnable(_pack_state(mana=850), apprentices)


def test_two_weaker_melee_may_still_be_opened_after_two_refusals():
    from wotlkbuddy.questing.encounter import pack_is_winnable
    bears = tuple(NS(entry=1797, classification='normal', level=13) for _ in range(2))
    assert pack_is_winnable(_pack_state(), bears)


def test_trainer_search_reaches_the_capital_when_nothing_is_closer():
    from wotlkbuddy.questing.service_travel import service_candidates, TRAINER_RADIUS
    radii = []

    def catalog(*, radius, **kw):
        radii.append(radius)
        return ('Cain Firesong',) if radius == TRAINER_RADIUS else ()
    got = service_candidates(profile=None, spawns=None, origin=None, map_id=0,
                             role='train', profiles_root=None, catalog=catalog)
    assert got == ('Cain Firesong',) and radii[-1] == TRAINER_RADIUS
    radii.clear()
    assert service_candidates(profile=None, spawns=None, origin=None, map_id=0,
                              role='merchant', profiles_root=None, catalog=catalog) == ()
    assert TRAINER_RADIUS not in radii


def test_a_free_attacker_is_found_before_the_caged_escort():
    # Live 20261210-013938: Apprentice 758 kept casting while the mage turned
    # on the sheeped 756 after killing 757.
    from wotlkbuddy.combat.crowd_control import free_attacker
    from wotlkbuddy.questing.encounter import Enemy
    sheep = Enemy('756', 1867, 'Dalaran Apprentice', Vec3(10, 0, 0), 13, 'normal', 241)
    free = Enemy('758', 1867, 'Dalaran Apprentice', Vec3(20, 0, 0), 14, 'normal', 263)
    dead = Enemy('757', 1867, 'Dalaran Apprentice', Vec3(5, 0, 0), 13, 'normal', 241)
    fight = NS(primary=dead, secondary=sheep)
    driver = NS(_encounter_attackers=None, _seen_attackers={'757', '756', '758'},
                combat_position=lambda s: NS(position=Vec3(0, 0, 0)),
                awareness=NS(survey=lambda s, w, probe=False: (s, (sheep, free), ())))
    state = NS(recent_kills=((1, '757', 'Dalaran Apprentice'),))
    assert free_attacker(state, fight, driver) is free
    driver._seen_attackers = {'757', '756'}
    assert free_attacker(state, fight, driver) is None


def test_fire_blast_samples_ride_right_after_the_player_line():
    from pathlib import Path
    lua = Path('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua').read_text(encoding='utf-8')
    player = lua.index('    appendLine(playerLine)\n')
    assert player < lua.index("appendLine(table.concat({'FB'") < lua.index('    appendPotionRows(appendLine,CAPACITY')


def test_the_same_town_route_failure_twice_starts_questing():
    # Live 20261213-235319: the potion trip failed the same way three times
    # (unverified elevator on the planned route), ~45s before questing.
    from wotlkbuddy.live.control import LiveControlError
    calls = []

    def progress(child, **kw):
        calls.append(child.only)
        raise LiveControlError('Route requires unverified vertical transport at leg 56')

    session, _ = _session(progress)
    while session.town_start_pending():
        session.town_start_done = session.town_start()
    assert calls == ['train', 'train']
