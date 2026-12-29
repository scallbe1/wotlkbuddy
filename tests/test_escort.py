"""Escort quests: classification, abandon and re-accept, follow, defend."""
from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import escort as E

ERLAND_ROUTE = (Vec3(1406.3, 1083.1, 52.6), Vec3(1370.2, 1084.0, 52.3), Vec3(1290.8, 1168.7, 52.6))
ROUTES = {1978: ERLAND_ROUTE}
ERLAND_XML = ('<Quest id="435" title="Escorting Erland" level="11">'
              '<Requirements SpecialFlags="2"/>'
              '<Receiver kind="creature" entry="1950" name="Rane Yorick"/>'
              '<Giver kind="creature" entry="1978" name="Deathstalker Erland"/>'
              '<Objectives><Objective type="no_numeric_objective"/></Objectives></Quest>')


def erland():
    return E.escort_definition(ET.fromstring(ERLAND_XML), ROUTES)


def test_the_bundled_routes_include_erland():
    route = E.load_routes()[1978]
    assert len(route) == 27 and route[0] == Vec3(1406.32, 1083.1, 52.55)


def test_an_escort_needs_an_event_flag_and_a_routed_giver():
    assert erland().npc_entry == 1978 and erland().route == ERLAND_ROUTE
    assert E.escort_definition(ET.fromstring(ERLAND_XML.replace('SpecialFlags="2"', 'SpecialFlags="0"')),
                               ROUTES) is None
    assert E.escort_definition(ET.fromstring(ERLAND_XML), {}) is None


def state(quests=(), guid='me', combat=False, dead=False):
    return NS(quests=tuple(quests), player=NS(guid=guid, in_combat=combat, dead=dead, level=18))


def quest(complete=False, failed=False, level=11):
    return NS(quest_id=435, level=level, complete=complete, failed=failed, title='Escorting Erland')


def test_pending_goes_anywhere_in_lowest_level_order():
    catalog = NS(records={435: ET.fromstring(ERLAND_XML)})
    far = NS(position=Vec3(500, 1600, 120))
    other = lambda level, qid=99: NS(quest_id=qid, level=level, complete=False, failed=False, title='x')
    assert E.pending_escort(state([quest()]), far, catalog, {}, routes=ROUTES).quest_id == 435
    assert E.pending_escort(state([quest(), other(21)]), far, catalog, {}, routes=ROUTES).quest_id == 435
    assert E.pending_escort(state([quest(), other(8)]), far, catalog, {}, routes=ROUTES) is None
    assert E.pending_escort(state([quest(), other(8)]), far, catalog, {}, routes=ROUTES,
                            deferred={99: 1.}).quest_id == 435  # a blocked lower quest does not hold it
    assert E.pending_escort(state([quest(complete=True)]), far, catalog, {}, routes=ROUTES) is None
    assert E.pending_escort(state([quest()]), far, catalog, {('me', 435): 2}, routes=ROUTES) is None


class Clock:
    def __init__(self):
        self.t = 0.

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def test_follow_walks_behind_him_defends_him_and_stops_when_complete():
    clock = Clock()
    walks, fights, logs = [], [], []
    frames = iter([state([quest()])]*3 + [state([quest(complete=True)])])
    npc_at = iter([Vec3(1380, 1084, 52), Vec3(1380, 1084, 52), Vec3(1360, 1085, 52)])
    wolf = NS(guid='w', entry=1765, name='Worg', position=Vec3(1372, 1086, 52), health=200)
    seen = iter([[], [wolf], []])

    def census(s, where):
        return [NS(entry=1978, position=next(npc_at), health=100)]

    result = E.follow(erland(), cap=lambda: next(frames),
                      position=lambda s: NS(position=Vec3(1400, 1083, 52), map_id=0),
                      census=census, enemies=lambda s, w: next(seen),
                      walk=lambda s, w, p: walks.append(p), engage=lambda s, t: fights.append(t.guid),
                      defend=lambda s: None, log=logs.append, sleep=clock.sleep, now=clock)
    assert result.quests[0].complete
    assert walks and walks[0].distance_to(Vec3(1380, 1084, 52)) == pytest.approx(E.FOLLOW_BEHIND)
    assert fights == ['w'] and any('attacking Deathstalker Erland' in line for line in logs)


def test_a_failed_quest_ends_the_follow():
    clock = Clock()
    with pytest.raises(E.EscortFailed):
        E.follow(erland(), cap=lambda: state([quest(failed=True)]), position=None, census=None,
                 enemies=None, walk=None, engage=None, defend=None, log=lambda _: None,
                 sleep=clock.sleep, now=clock)


def test_losing_sight_of_him_fails_after_a_grace_period():
    clock = Clock()
    walked = []
    with pytest.raises(E.EscortFailed, match='lost sight'):
        E.follow(erland(), cap=lambda: state([quest()]),
                 position=lambda s: NS(position=Vec3(1400, 1083, 52), map_id=0),
                 census=lambda s, w: [], enemies=lambda s, w: [],
                 walk=lambda s, w, p: (walked.append(p), clock.sleep(1)),
                 engage=None, defend=None, log=lambda _: None, sleep=clock.sleep, now=clock)
    assert walked


def test_an_escort_in_the_journal_is_abandoned_then_accepted_again():
    from wotlkbuddy.questing.quest_offers import ACCEPTED_AT
    ACCEPTED_AT.pop(435, None)
    clock = Clock()
    journal = [quest()]
    chat, logs = [], []
    driver = NS(chat=lambda c: (chat.append(c), journal.clear()))

    def take(**kw):
        assert kw['allowed_quest_ids'] == frozenset({435})
        assert any(s.kind == 'pickup' and s.quest_id == 435 and s.entry == 1978 for s in kw['profile'].steps)
        journal.append(quest())
        return (435,)

    visits = []
    args = NS()
    import dataclasses

    @dataclasses.dataclass(frozen=True)
    class Profile:
        steps: tuple = ()

    E.run_escort(erland(), args=args, profile=Profile(), cap=lambda: state(journal),
                 driver=driver, nav=None, db=None, pid=1, log=logs.append,
                 visit=lambda escort, profile=None: visits.append(escort.npc_entry), take=take,
                 follow_kwargs=dict(position=lambda s: NS(position=Vec3(1400, 1083, 52)),
                                    census=lambda s, w: [], enemies=None, walk=lambda s, w, p: journal.__setitem__(0, quest(complete=True)),
                                    engage=None, defend=None),
                 sleep=clock.sleep, now=clock)
    assert chat == ['/wbtabandon 435'] and visits == [1978]
    assert args._escort_memory[('me', 435)] == 1


def test_a_running_escort_is_resumed_not_abandoned():
    clock = Clock()
    clock.t = 100.
    chat = []
    args = NS(_escort_memory={('me', 435): 1, ('started', 'me', 435): 60.})
    journal = [quest()]
    E.run_escort(erland(), args=args, profile=None, cap=lambda: state(journal),
                 driver=NS(chat=chat.append), nav=None, db=None, pid=1, log=lambda _: None,
                 visit=None, take=None,
                 follow_kwargs=dict(position=lambda s: NS(position=Vec3(1400, 1083, 52)),
                                    census=lambda s, w: [], enemies=None,
                                    walk=lambda s, w, p: journal.__setitem__(0, quest(complete=True)),
                                    engage=None, defend=None),
                 sleep=clock.sleep, now=clock)
    assert chat == [] and args._escort_memory[('me', 435)] == 1


def test_an_escort_accepted_moments_ago_is_followed_not_abandoned():
    # Live 20261220-022244: the ordinary pickup accepted Escorting Erland,
    # which starts his walk; two seconds later the escort abandoned it as a
    # stale copy and Erland, already walking, would not give it again.
    from time import monotonic
    from wotlkbuddy.questing.quest_offers import ACCEPTED_AT
    ACCEPTED_AT[435] = monotonic() - 2
    try:
        clock = Clock()
        chat, logs = [], []
        args = NS()
        journal = [quest()]
        E.run_escort(erland(), args=args, profile=None, cap=lambda: state(journal),
                     driver=NS(chat=chat.append), nav=None, db=None, pid=1, log=logs.append,
                     visit=None, take=None,
                     follow_kwargs=dict(position=lambda s: NS(position=Vec3(1400, 1083, 52)),
                                        census=lambda s, w: [], enemies=None,
                                        walk=lambda s, w, p: journal.__setitem__(0, quest(complete=True)),
                                        engage=None, defend=None),
                     sleep=clock.sleep, now=clock)
    finally:
        ACCEPTED_AT.pop(435, None)
    assert chat == [] and args._escort_memory[('me', 435)] == 1
    assert any('not abandoning' in line for line in logs)


def test_only_an_exact_quest_id_abandon_is_an_allowed_chat_command():
    from wotlkbuddy.questing.interaction import KeyboardQuestInput
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    for bad in ('/wbtabandon', '/wbtabandon 0', '/wbtabandon 435;AbandonQuest()', '/wbtabandon -1'):
        with pytest.raises(ValueError, match='Only verified quest-targeting'):
            driver.chat(bad)
    import re
    assert re.fullmatch(r'/wbtabandon [1-9][0-9]{0,5}', '/wbtabandon 435')


def test_a_failed_quest_is_decoded_from_the_addon():
    from wotlkbuddy.live.codec import parse_payload
    player = (b'P\tYeynot\t0x00112233\t16\t451\t500\t0\t0\t0.45100\t0.62000\t'
              b'1\t12\tLoch Modan\t\t\n')
    failed = parse_payload(player + b'Q\t435\t11\t2\tEscorting Erland\n', 1).quests[0]
    running = parse_payload(player + b'Q\t435\t11\t0\tEscorting Erland\n', 1).quests[0]
    assert failed.failed and not failed.complete
    assert not running.failed and not running.complete


def test_the_live_walk_passes_the_travel_parameter_checks(monkeypatch):
    """Live 20261212: 'Invalid bounded travel parameters' (max_seconds=4)
    stopped the run right after Erland started walking."""
    from wotlkbuddy.questing import escort_session
    from wotlkbuddy.live import world_position

    class Sampled(Exception):
        pass

    def sample_raises(*a, **k):
        raise Sampled

    monkeypatch.setattr(world_position, 'verified_live_position', sample_raises)
    here = NS(map_id=0, position=Vec3(1403, 1084, 52.6))
    nav = NS(find_path=lambda m, a, b: [a, b], segment_clear=lambda m, a, b: True)
    driver = NS(awareness=object(), emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True, keyboard=None)
    walk = escort_session.live_follow_kwargs(cap=lambda: None, driver=driver, nav=nav, pid=1,
                                             log=lambda _: None)['walk']
    with pytest.raises(Sampled):  # got past parameter validation to the first sample
        walk(None, here, Vec3(1406, 1085, 52.8))


def test_an_escort_taken_in_an_ordinary_pickup_is_followed_at_once(monkeypatch):
    """Live: the catch-up accepted 'Escorting Erland' and went back to other
    work while Erland walked off alone. The pickup now hands over to the follow."""
    from wotlkbuddy.questing import escort_session as S
    catalog = NS(records={435: ET.fromstring(ERLAND_XML)})
    monkeypatch.setattr('wotlkbuddy.questing.quest_metadata.metadata_for', lambda db: catalog)
    monkeypatch.setattr(E, 'load_routes', lambda path=None: ROUTES)
    ran = []
    monkeypatch.setattr(S, 'run_live_escort', lambda args, escort, **_: ran.append(escort.quest_id) or True)
    args, logs = NS(), []
    assert S.follow_accepted_escort(args, (435,), profile=None, location=None, cap=lambda: state(),
                                    driver=None, nav=None, db=object(), pid=1, report={},
                                    log=logs.append, now=lambda: 50.)
    assert ran == [435] and 'following him instead of moving on' in logs[-1]
    # run_escort then resumes the walk instead of abandoning the fresh quest
    assert args._escort_memory == {('me', 435): 1, ('started', 'me', 435): 50.}
    assert not S.follow_accepted_escort(args, (425,), profile=None, location=None, cap=lambda: state(),
                                        driver=None, nav=None, db=object(), pid=1, report={},
                                        log=logs.append)


def test_the_offer_sweep_reports_accepted_quests_to_the_escort_follower():
    import inspect
    from wotlkbuddy.questing import local_offers
    source = inspect.getsource(local_offers.collect_profile_offers)
    assert 'on_accepted(accepted[giver.name])' in source
    assert local_offers.escort_follower(NS(), db=None) is None


def test_after_an_escort_he_looks_at_his_quests_again(monkeypatch):
    """Live 20261228-161552: 'Freedom to Ruul' done, he left for Stonetalon and came back to hand it in."""
    from wotlkbuddy.questing import escort_session, local_offers
    from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
    over = []
    monkeypatch.setattr(escort_session, 'follow_accepted_escort', lambda *a, **k: over.pop())
    follow = local_offers.escort_follower(NS(), db=object(), cap=lambda: NS(player=NS(guid='me')))
    over[:] = [True, False]
    follow((1,))                        # no escort among them
    with pytest.raises(HuntSliceExpired) as caught:
        follow((6482,))
    assert caught.value.guid == 'me'


def test_a_hand_in_waits_while_an_escort_is_under_way():
    # Live 20261221-030551: a fight broke off the follow and the next cycle
    # went to hand in Rot Hide Origins, leaving Erland on his own.
    from argparse import Namespace
    from wotlkbuddy.questing.escort import running_escort
    from wotlkbuddy.questing.quest_batching import choose_ready_turnin
    escort_quest = quest()
    ready = NS(quest_id=444, complete=True, title='Rot Hide Origins', level=17)
    st = NS(player=NS(guid='me'), quests=[escort_quest, ready])
    args = Namespace(only='objectives', _continuous_training_check=True,
                     _escort_memory={('started', 'me', 435): 100.})
    assert running_escort(args, st, now=lambda: 160.) is escort_quest
    assert running_escort(args, st, now=lambda: 100. + E.ESCORT_SECONDS + 1) is None
    from time import monotonic
    args._escort_memory[('started', 'me', 435)] = monotonic()
    logs = []
    assert choose_ready_turnin(args, None, st, None, log=logs.append) is None
    assert any('under way' in line for line in logs)


def test_the_escort_does_not_run_at_the_attacker_while_casting(monkeypatch):
    # Live 20261221-030551: he started a Frostbolt, then walked at the worg
    # (no spell ready during the cast), breaking the cast each time.
    from wotlkbuddy.questing import escort_session
    import wotlkbuddy.combat.runtime as runtime
    import wotlkbuddy.live.world_position as wp
    monkeypatch.setattr(escort_session, 'real_sleep', lambda s: None)
    monkeypatch.setattr(wp, 'verified_live_position', lambda s, pid: (1, NS(position=Vec3(0, 0, 0), map_id=0)))
    monkeypatch.setattr(runtime, 'selected_action', lambda s, opening: None)
    frame = NS(player=NS(in_combat=False, target_guid='w'), current_cast_remaining_ms=0,
               fireball_cast_remaining_ms=0)
    driver = NS(awareness=NS(acquire=lambda s, g, e: s), emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    kw = escort_session.live_follow_kwargs(cap=lambda: frame, driver=driver, nav=None, pid=1, log=lambda _: None)
    monkeypatch.setitem(kw['engage'].__globals__, 'real_sleep', lambda s: None)
    near = NS(guid='w', entry=1766, name='Mottled Worg', position=Vec3(15, 0, 0))
    engage = kw['engage']
    # nav is None: any walk would raise, so getting through means he stood still.
    frame.current_cast_remaining_ms = 900
    engage(frame, near)              # mid-cast: waits
    frame.current_cast_remaining_ms = 0
    engage(frame, near)              # no spell ready, in reach: waits
    far = NS(guid='w', entry=1766, name='Mottled Worg', position=Vec3(45, 0, 0))
    with pytest.raises(AttributeError):
        engage(frame, far)           # out of reach: he walks (here: into the missing nav)


def corner(monkeypatch, *, sees, casts):
    """Live kwargs with a Marine 20 yards off round a corner; `sees(x)` says whether a spell gets there."""
    from wotlkbuddy.live import world_travel
    from wotlkbuddy.questing import escort_session, sight
    import wotlkbuddy.combat.runtime as runtime
    import wotlkbuddy.live.world_position as wp
    world = NS(x=0., cast=False, spells=0, logs=[])
    monkeypatch.setattr(escort_session, 'real_sleep', lambda s: None)
    monkeypatch.setattr(wp, 'verified_live_position', lambda s, pid: (1, NS(position=Vec3(world.x, 0, 0), map_id=1)))
    monkeypatch.setattr(sight, 'no_shot', lambda m, a, b: not sees(a.x))
    monkeypatch.setattr(runtime, 'selected_action', lambda s, opening: NS(spell_id=1, name='Frostbolt', key='5'))

    def walked(path, **_):
        world.x = path[-1].x
    monkeypatch.setattr(world_travel, 'follow_world_path', walked)
    monkeypatch.setattr(world_travel, 'validate_nav_path', lambda raw, *a, **k: raw)

    def frame():
        now, world.cast = world.cast, False
        return NS(player=NS(in_combat=False, target_guid='w', dead=False), fireball_cast_remaining_ms=0,
                  current_cast_remaining_ms=900 if now else 0)

    def cast(_, spell):
        world.spells += 1
        world.cast = casts(world.x)
    driver = NS(awareness=NS(acquire=lambda s, g, e: s), emergency_stop_requested=lambda: False, keyboard=None,
                wow_is_foreground=lambda: True, cast_action_spell=cast)
    nav = NS(find_path=lambda m, a, b: [a, b])
    kw = escort_session.live_follow_kwargs(cap=frame, driver=driver, nav=nav, pid=1, log=world.logs.append)
    marine = NS(guid='w', entry=3385, name='Theramore Marine', position=Vec3(20, 0, 0))
    return world, lambda: kw['engage'](frame(), marine)


def test_he_walks_round_the_corner_to_who_beats_his_charge(monkeypatch):
    world, engage = corner(monkeypatch, sees=lambda x: x >= 9, casts=lambda x: x >= 9)
    engage()
    assert 9 <= world.x < 12 and world.spells == 1      # as far as he needs, then the spell


def test_a_spell_that_never_starts_moves_him_though_the_map_shows_no_wall(monkeypatch):
    # Live 20261228-030952: 46 Frostbolts in half a minute, none of them cast.
    world, engage = corner(monkeypatch, sees=lambda x: True, casts=lambda x: x >= 14)
    for _ in range(4):
        engage()
    assert world.x >= 14 and world.spells <= 4
    at = world.x
    engage()
    assert world.x == at                # he sees it now: he stands and casts


def test_a_step_that_goes_wrong_does_not_end_the_escort():
    from wotlkbuddy.live.control import LiveControlError
    clock, logs = Clock(), []
    frames = iter([state([quest()])]*2 + [state([quest(complete=True)])])

    def turned_by_hand(*_):
        raise LiveControlError('Unexpected movement during stationary turn')
    wolf = NS(guid='w', entry=1765, name='Worg', position=Vec3(1372, 1086, 52), health=200)
    follow = dict(position=lambda s: NS(position=Vec3(1375, 1083, 52), map_id=0), defend=None, walk=None,
                  census=lambda s, w: [NS(entry=1978, position=Vec3(1372, 1083, 52), health=100)],
                  enemies=lambda s, w: [wolf], engage=turned_by_hand, log=logs.append, sleep=clock.sleep, now=clock)
    assert E.follow(erland(), cap=lambda: next(frames), **follow).quests[0].complete
    frames = iter([state([quest()])]*2)
    with pytest.raises(LiveControlError):       # Escape still ends it
        E.follow(erland(), cap=lambda: next(frames), halted=lambda: True, **follow)


def test_a_restarted_bot_joins_him_on_his_way_instead_of_giving_the_quest_back():
    start = erland().route[0]
    away = Vec3(start.x+20, start.y, start.z)
    look = lambda at: dict(position=lambda s: NS(position=away, map_id=0),
                           census=lambda s, w: [NS(entry=1978, position=at, health=100)])
    assert E.on_his_way(erland(), None, **look(away)) and not E.on_his_way(erland(), None, **look(start))
    assert E.under_way({('started', 'me', 435): 100., ('me', 435): 1}, now=lambda: 160.)
    assert not E.under_way({('started', 'me', 435): 100.}, now=lambda: 100.+E.ESCORT_SECONDS)


def test_he_turns_to_the_attacker_before_he_picks_it(monkeypatch):
    """Live 20261229-004432: his back to them after a Blink, 'could not be selected' for 17 seconds; Piznik was dead."""
    from wotlkbuddy.questing import escort_session, threat_scan
    order, frame = [], NS(player=NS(in_combat=False, target_guid='', guid='me'), current_cast_remaining_ms=900)
    monkeypatch.setattr(threat_scan, 'face_pick', lambda s, guid, *a, **k: order.append('turn') or s)
    aware = NS(missed={'rat': 9.}, acquire=lambda s, g, e: order.append(('pick', dict(aware.missed))) or s)
    driver = NS(awareness=aware, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    monkeypatch.setattr('wotlkbuddy.live.world_position.verified_live_position',
                        lambda s, pid: (1, NS(position=Vec3(0, 0, 0), map_id=1)))
    monkeypatch.setattr('wotlkbuddy.questing.sight.no_shot', lambda *a: False)
    kw = escort_session.live_follow_kwargs(cap=lambda: frame, driver=driver, nav=None, pid=1, log=lambda _: None)
    kw['engage'](frame, NS(guid='rat', entry=4001, name='Rat', position=Vec3(-25, 0, 0)))
    assert order == ['turn', ('pick', {})]


def test_an_escort_the_operator_does_not_want_is_left_alone(monkeypatch):
    """The operator 20261228 of Gerenzo's Orders: 'Should probably blacklist that quest'. It may still be in the journal."""
    catalog = NS(records={435: ET.fromstring(ERLAND_XML)})
    here = NS(position=ERLAND_ROUTE[0])
    monkeypatch.setattr('wotlkbuddy.questing.group_quests.not_for_him', lambda quest, level: quest == 435)
    assert E.pending_escort(state([quest()]), here, catalog, {}, routes=ROUTES) is None
