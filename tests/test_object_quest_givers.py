"""Object quest givers (Wanted: Maggot Eye and friends): profile parsing,
candidate discovery, sweep merge, and defer reasons."""
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import local_offers
from wotlkbuddy.questing.npc_catalog import profile_object_givers
from wotlkbuddy.questing.profile import load_questing_profile
from wotlkbuddy.live.control import LiveControlError

POSTER = Vec3(2285.97, 288.693, 35.18)


def _telemetry(*, quests=(), completed=(), level=12):
    return NS(player=NS(guid='p', level=level, dead=False, in_combat=False),
              resources=NS(race_token='SCOURGE', class_token='MAGE'),
              quests=[NS(quest_id=q) for q in quests],
              quest_completions=list(completed), truncated=False,
              merchant_open=False, dialog=None)


def _poster_step():
    return NS(kind='pickup', giver_type='object', supported=True, entry=711,
              npc_name='Wanted!', quest_id=398, conditions=(),
              world_position=POSTER, name='Wanted: Maggot Eye')


def _profile(steps):
    return NS(steps=steps)


def test_profile_parses_object_giver_type(tmp_path=None):
    with tempfile.TemporaryDirectory() as here:
        path = Path(here) / 'p.xml'
        path.write_text('''<HBProfile Name="test" MinLevel="1" MaxLevel="12">
          <QuestOrder>
            <Quest Id="398" Name="Wanted: Maggot Eye"/>
            <PickUp QuestId="398" QuestName="Wanted: Maggot Eye" GiverName="Wanted!"
                    GiverId="711" GiverType="Object" X="2285.97" Y="288.693" Z="35.18"/>
            <PickUp QuestId="363" QuestName="Rude Awakening" GiverName="Undertaker Mordo"
                    GiverId="14595" X="1" Y="2" Z="3"/>
          </QuestOrder>
        </HBProfile>''', encoding='utf-8')
        profile = load_questing_profile(path)
        pickups = [s for s in profile.steps if s.kind == 'pickup']
        by_id = {s.quest_id: s for s in pickups}
        assert by_id[398].giver_type == 'object'
        assert by_id[363].giver_type == 'npc'


def test_object_givers_exclude_journal_and_completed():
    steps = [_poster_step()]
    found = profile_object_givers(profile=_profile(steps),
        telemetry=_telemetry(), origin=Vec3(2280., 250., 35.), map_id=0)
    assert [g.name for g in found] == ['Wanted!']
    assert found[0].role == 'object' and found[0].distance < 60
    assert profile_object_givers(profile=_profile(steps),
        telemetry=_telemetry(quests=[398]), origin=Vec3(0, 0, 0), map_id=0) == ()
    assert profile_object_givers(profile=_profile(steps),
        telemetry=_telemetry(completed=[(398, True)]),
        origin=Vec3(0, 0, 0), map_id=0) == ()
    assert profile_object_givers(profile=None, telemetry=_telemetry(),
        origin=Vec3(0, 0, 0), map_id=0) == ()


def _sweep(monkeypatch, *, objects, accept=None, visit=None):
    state = _telemetry()
    where = NS(position=Vec3(2280., 250., 35.), map_id=0)
    visits = []
    monkeypatch.setattr(local_offers, 'nearby_profile_quest_givers',
                        lambda **kw: [])
    monkeypatch.setattr(local_offers, 'profile_object_givers',
                        lambda **kw: objects)
    monkeypatch.setattr(local_offers, 'visit_npc',
                        visit or (lambda **kw: visits.append(kw['npc_id']) or NS(dialog=None)))
    monkeypatch.setattr(local_offers, 'accept_npc_offers',
                        accept or (lambda **kw: ()))
    logs = []
    accepted = local_offers.collect_profile_offers(
        profile=_profile([_poster_step()]), location=lambda: (state, where),
        cap=lambda: state,
        driver=NS(emergency_stop_requested=lambda: False,
                  wow_is_foreground=lambda: True),
        nav=None, db=None, pid=1, hud=Mock(), set_native_status=Mock(),
        log=logs.append, memory={}, now=lambda: 100.)
    return accepted, visits, logs


def test_sweep_visits_and_accepts_object_giver(monkeypatch):
    near = [NS(name='Wanted!', entry=711, distance=42.0, position=POSTER,
               source='profile object step', role='object')]
    accepted, visits, logs = _sweep(
        monkeypatch, objects=near, accept=lambda **kw: (398,))
    assert accepted == {'Wanted!': (398,)}
    assert visits == [711]
    assert any('Object quest givers in range' in line for line in logs)


def test_sweep_logs_far_object_giver_reason(monkeypatch):
    far = [NS(name='Wanted!', entry=711, distance=900.0, position=POSTER,
              source='profile object step', role='object')]
    accepted, visits, logs = _sweep(monkeypatch, objects=far,
        accept=lambda **kw: pytest.fail('should not visit far giver'))
    assert accepted == {} and visits == []
    assert any('outside sweep distance this cycle' in line for line in logs)


def test_object_accept_error_defers_without_crashing(monkeypatch):
    near = [NS(name='Wanted!', entry=711, distance=42.0, position=POSTER,
               source='profile object step', role='object')]

    def boom(**kw):
        raise LiveControlError('Wanted!: interaction opened no verifiable quest dialogue')
    accepted, visits, logs = _sweep(monkeypatch, objects=near, accept=boom)
    assert accepted == {'Wanted!': ()}
    assert any('object giver stopped' in line for line in logs)


CALVIN = Vec3(2126.65, 1305.98, 53.99)


def _continuous(monkeypatch, *, givers, offer, recovery_memory):
    from wotlkbuddy.questing import missed_quests
    state = _telemetry()
    where = NS(position=Vec3(2240., 240., 34.), map_id=0)
    visits, logs = [], []
    monkeypatch.setattr(local_offers, 'nearby_profile_quest_givers',
                        lambda **kw: givers)
    monkeypatch.setattr(local_offers, 'profile_object_givers', lambda **kw: [])
    monkeypatch.setattr(missed_quests, 'recovery_offers',
                        lambda *a, **kw: () if offer is None else (offer,))
    monkeypatch.setattr(local_offers, 'plan_recovery_offer',
                        lambda candidates, **kw: candidates[0] if candidates else None)
    monkeypatch.setattr(local_offers, 'visit_npc',
                        lambda **kw: visits.append(kw['npc_id']) or NS(dialog=None))
    monkeypatch.setattr(local_offers, 'visit_remote_quest_giver',
                        lambda giver, **kw: visits.append(giver.entry) or NS(dialog=None))
    monkeypatch.setattr(local_offers, 'accept_npc_offers',
                        lambda **kw: tuple(sorted(kw.get('allowed_quest_ids') or ())))
    accepted = local_offers.collect_profile_offers(
        profile=_profile([_poster_step()]), location=lambda: (state, where),
        cap=lambda: state,
        driver=NS(emergency_stop_requested=lambda: False,
                  wow_is_foreground=lambda: True),
        nav=None, db=object(), pid=1, hud=Mock(), set_native_status=Mock(),
        log=logs.append, memory=None, now=lambda: 100.,
        recovery_memory=recovery_memory)
    return accepted, visits, logs


def _offer():
    giver = NS(name='Calvin Montague', entry=6784, distance=1071.0,
               position=CALVIN, source='quest catch-up', role='quest')
    return NS(giver=giver, quest_ids=frozenset({8, 590}))


def test_continuous_run_walks_to_distant_giver(monkeypatch):
    memory = {}
    accepted, visits, logs = _continuous(
        monkeypatch, givers=[], offer=_offer(), recovery_memory=memory)
    assert accepted == {'Calvin Montague': (8, 590)}
    assert visits == [6784]
    assert any('Quest catch-up' in line for line in logs)
    assert ('p', 12, 6784) in memory  # stamp prevents retry ping-pong


def test_continuous_recovery_only_when_nothing_local(monkeypatch):
    nearby = [NS(name='A', entry=1, distance=10.0, position=Vec3(10, 0, 0),
                 source='profile', role='quest')]
    called = []
    accepted, visits, logs = _continuous(
        monkeypatch, givers=nearby, offer=_offer(), recovery_memory={})
    assert visits == [1]  # local giver handled; no long walk planned


def test_continuous_recovery_skipped_without_memory(monkeypatch):
    accepted, visits, logs = _continuous(
        monkeypatch, givers=[], offer=_offer(), recovery_memory=None)
    assert accepted == {} and visits == []


def test_resolve_spawn_object_giver_uses_step_position():
    from wotlkbuddy.questing.npc_visit import resolve_npc_spawn
    world = NS(map_id=0, position=Vec3(2240., 240., 34.))
    dest = resolve_npc_spawn(None, world, 711, 'Wanted!', 240, POSTER,
                             object_giver=True)
    assert dest == POSTER


def test_recovery_offers_include_object_steps_without_spawn_db():
    # A poster pickup must reach catch-up using the step's own coordinates;
    # an empty spawn DB must not exclude it.
    from wotlkbuddy.questing.missed_quests import recovery_offers
    profile = _profile([_poster_step()])
    state = _telemetry(quests=())
    current = NS(position=Vec3(2240., 240., 34.), map_id=0)
    offers = recovery_offers(profile, state, current, Mock(), {},
                             now=100., radius=4000)
    assert [o.giver.entry for o in offers] == [711]
    assert offers[0].giver.role == 'object'
    assert offers[0].giver.position == POSTER


def test_object_visit_error_defers_without_killing_run(monkeypatch):
    near = [NS(name='Wanted!', entry=711, distance=22.0, position=POSTER,
               source='profile object step', role='object')]

    def boom(**kw):
        raise LiveControlError('No verified nearby spawn of Wanted! (711)')
    accepted, visits, logs = _sweep(monkeypatch, objects=near, visit=boom)
    assert any('unavailable' in line and 'deferring' in line for line in logs)


def test_object_interact_opens_dialog_and_reports_telemetry():
    from wotlkbuddy.questing.npc_visit import open_object_giver_dialog
    none_state = NS(truncated=False, dialog=NS(kind='none'),
                    player=NS(target_name='', target_guid=''))
    opened = NS(truncated=False, dialog=NS(kind='quest'), player=NS())
    interacts = []
    driver = NS(interact=lambda: interacts.append(1))
    times = [0.0]
    log_lines = []
    result = open_object_giver_dialog(
        lambda: opened if len(interacts) == 2 else none_state, driver,
        lambda d: times.append(times[-1] + d), lambda: times[-1],
        log_lines.append)
    assert result is opened
    assert len(interacts) == 2
    assert log_lines[0].startswith(
        'Object interact attempt 1 opened no dialog (client target: none / none)')
    assert log_lines[1] == 'Object dialog opened (interact attempt 2)'


def test_object_interact_gives_up_honestly_after_two_attempts():
    from wotlkbuddy.questing.npc_visit import open_object_giver_dialog
    none_state = NS(truncated=False, dialog=NS(kind='none'),
                    player=NS(target_name='Rat', target_guid='0xF130000000000001'))
    interacts = []
    driver = NS(interact=lambda: interacts.append(1))
    times = [0.0]
    log_lines = []
    result = open_object_giver_dialog(
        lambda: none_state, driver,
        lambda d: times.append(times[-1] + d), lambda: times[-1],
        log_lines.append)
    assert result is None
    assert len(interacts) == 2
    assert 'client target: Rat / 0xF130000000000001' in log_lines[-1]


def test_object_interact_sweep_opens_dialog_after_direct_miss():
    from wotlkbuddy.questing.npc_visit import open_object_giver_dialog
    none_state = NS(truncated=False, dialog=NS(kind='none'),
                    player=NS(target_name='', target_guid=''))
    opened = NS(truncated=False, dialog=NS(kind='quest'), player=NS())
    events = []
    driver = NS(interact=lambda: events.append('interact'),
                sweep_turn_and_interact=lambda: events.append('sweep'))
    times = [0.0]
    log_lines = []
    result = open_object_giver_dialog(
        lambda: opened if 'sweep' in events else none_state, driver,
        lambda d: times.append(times[-1] + d), lambda: times[-1],
        log_lines.append)
    assert result is opened
    assert events == ['interact', 'sweep']
    assert any('sweep' in line for line in log_lines)
    assert log_lines[-1] == 'Object dialog opened (interact attempt 2)'


def test_object_cursor_click_opens_dialog_after_verified_hover():
    from wotlkbuddy.questing.npc_visit import open_object_giver_dialog
    none_state = NS(truncated=False, dialog=NS(kind='none'),
                    mouse_world_name='', player=NS(target_name='',
                                                   target_guid=''))
    hovered = NS(truncated=False, dialog=NS(kind='none'),
                 mouse_world_name='Wanted!', player=NS())
    opened = NS(truncated=False, dialog=NS(kind='quest'),
                mouse_world_name='Wanted!', player=NS())
    events = []
    driver = NS(interact=lambda: events.append('interact'),
                sweep_turn_and_interact=lambda: events.append('sweep'))
    mouse = NS(move=lambda x, y: events.append('move'),
               right_click=lambda: events.append('click'))

    def capture():
        if 'click' in events:
            return opened
        if events[-1:] == ['move']:
            return hovered
        return none_state

    times = [0.0]
    log_lines = []
    result = open_object_giver_dialog(
        capture, driver, lambda d: times.append(times[-1] + d),
        lambda: times[-1], log_lines.append, name='Wanted!', mouse=mouse)
    assert result is opened
    assert events == ['interact', 'sweep', 'move', 'click']
    assert log_lines[-1] == "Object dialog opened (cursor click on 'Wanted!')"


def test_object_cursor_click_requires_two_consecutive_hovers():
    from wotlkbuddy.questing.npc_visit import open_object_giver_dialog
    none_state = NS(truncated=False, dialog=NS(kind='none'),
                    mouse_world_name='', player=NS(target_name='',
                                                   target_guid=''))
    events = []
    driver = NS(interact=lambda: events.append('interact'))
    mouse = NS(move=lambda x, y: events.append('move'),
               right_click=lambda: events.append('click'))
    hovers = [0]

    def capture():
        # Tooltip flickers on the first probe hover only: never click it.
        if events[-1:] == ['move']:
            hovers[0] += 1
            if hovers[0] == 1:
                return NS(truncated=False, dialog=NS(kind='none'),
                          mouse_world_name='Wanted!', player=NS())
        return none_state

    times = [0.0]
    log_lines = []
    result = open_object_giver_dialog(
        capture, driver, lambda d: times.append(times[-1] + d),
        lambda: times[-1], log_lines.append, name='Wanted!', mouse=mouse)
    assert result is None
    assert 'click' not in events
    assert log_lines[-1].startswith('Object cursor click found no')


def test_accept_guard_trusts_object_targets_by_guid_series():
    from wotlkbuddy.questing.quest_offers import accept_npc_offers
    import pytest
    # 3.3.5 telemetry cannot see a game-object target at all; object mode
    # must reach the dialog check with no target instead of failing identity.
    st = NS(sequence=1, truncated=False, quests=[], dialog=None,
            player=NS(guid='p', level=12, dead=False, in_combat=False,
                      target_name='', target_guid=''))
    driver = NS(emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True)
    with pytest.raises(LiveControlError, match='telemetry missing'):
        accept_npc_offers(npc_name='Wanted!', npc_id=711, capture=lambda: st,
                          driver=driver, object_giver=True)
    with pytest.raises(LiveControlError, match='changed during quest'):
        accept_npc_offers(npc_name='Wanted!', npc_id=711, capture=lambda: st,
                          driver=driver)


def test_object_detail_panel_counts_as_opened_dialog():
    # A single-offer poster opens QuestFrameDetailPanel directly, with no
    # gossip frame; 'detail' IS the opened dialog and must not be dismissed.
    from wotlkbuddy.questing.npc_visit import open_object_giver_dialog
    none_state = NS(truncated=False, dialog=NS(kind='none'),
                    mouse_world_name='', player=NS(target_name='',
                                                   target_guid=''))
    hovered = NS(truncated=False, dialog=NS(kind='none'),
                 mouse_world_name='Wanted!', player=NS())
    opened = NS(truncated=False, dialog=NS(kind='detail'),
                mouse_world_name='Wanted!', player=NS())
    events = []
    driver = NS(interact=lambda: events.append('interact'),
                sweep_turn_and_interact=lambda: events.append('sweep'))
    mouse = NS(move=lambda x, y: events.append('move'),
               right_click=lambda: events.append('click'))

    def capture():
        if 'click' in events:
            return opened
        if events[-1:] == ['move']:
            return hovered
        return none_state

    times = [0.0]
    log_lines = []
    result = open_object_giver_dialog(
        capture, driver, lambda d: times.append(times[-1] + d),
        lambda: times[-1], log_lines.append, name='Wanted!', mouse=mouse)
    assert result is opened
    assert events == ['interact', 'sweep', 'move', 'click']
    assert log_lines[-1] == "Object dialog opened (cursor click on 'Wanted!')"


def test_sweep_passes_object_detail_visit_to_accept(monkeypatch):
    near = [NS(name='Wanted!', entry=711, distance=42.0, position=POSTER,
               source='profile object step', role='object')]
    seen = {}
    def accept(**kw):
        seen.update(kw)
        return (398,)
    def visit(**kw):
        return NS(dialog=NS(kind='detail'))
    accepted, _, _ = _sweep(monkeypatch, objects=near, accept=accept,
                            visit=visit)
    assert accepted == {'Wanted!': (398,)}
    assert seen['object_giver'] is True
    assert seen['accept_existing_detail'] is True


def _offer_frame(seq, *, dialog, quests=()):
    return NS(truncated=False, sequence=seq, quests=list(quests),
              quest_completions=[], merchant_open=False, dialog=dialog,
              resources=NS(race_token='SCOURGE', class_token='MAGE'),
              player=NS(guid='p', level=12, dead=False, in_combat=False,
                        target_name='', target_guid='F130000000000001'))


def test_object_detail_accepts_without_unit_target(monkeypatch):
    # The poster run: cursor click already opened the detail panel, the
    # player has no unit target, and the profile alone must authorize the
    # single AcceptQuest() for quest 398.
    from itertools import count
    from wotlkbuddy.questing.quest_offers import accept_npc_offers
    detail = NS(kind='detail', quest_id=398, title='Wanted: Maggot Eye')
    journal_entry = NS(quest_id=398, title='Wanted: Maggot Eye')
    frames = [
        _offer_frame(1, dialog=detail),
        _offer_frame(2, dialog=detail),
        _offer_frame(3, dialog=NS(kind='none', quest_id=0, title=''),
                     quests=[journal_entry]),
    ]
    ticks = count()
    def capture():
        return frames[min(next(ticks), len(frames) - 1)]
    commands = []
    driver = NS(chat=commands.append, interact=lambda: None,
                emergency_stop_requested=lambda: False,
                wow_is_foreground=lambda: True, on_aggro=lambda s: None)
    accepted = accept_npc_offers(
        npc_name='Wanted!', npc_id=711, capture=capture, driver=driver,
        profile=_profile([_poster_step()]), object_giver=True,
        accept_existing_detail=True, sleep=lambda _s: None)
    assert accepted == (398,)
    assert '/run AcceptQuest()' in commands
    assert 'F' not in commands  # no re-interact: the panel was already ours


def test_creature_detail_still_requires_target_identity():
    from wotlkbuddy.questing.quest_offers import matching_direct_offer
    creature_step = NS(kind='pickup', giver_type='npc', supported=True,
                       entry=5759, npc_name='Nurse Neela', quest_id=100,
                       conditions=(), world_position=None,
                       name='Apprentice First Aid (test)')
    frame = _offer_frame(1, dialog=NS(kind='detail', quest_id=100,
                                      title='Apprentice First Aid (test)'))
    profile = _profile([creature_step])
    assert matching_direct_offer(profile, frame, 5759, 'Nurse Neela') is None
    frame_no_target_name = _offer_frame(1, dialog=NS(
        kind='detail', quest_id=398, title='Wanted: Maggot Eye'))
    poster = matching_direct_offer(
        _profile([_poster_step()]), frame_no_target_name, 711, 'Wanted!')
    assert poster is not None and poster.quest_id == 398


def test_object_offer_respects_realm_level_requirements(tmp_path):
    # The same metadata gate applies to every object starter, not just this
    # particular wanted poster. Supply a local realm export to verify it.
    (tmp_path / 'QuestMetadata.local.tsv').write_text(
        '398\t8\t10\t0\t0\t0\t0\t0\t2\t0\n', encoding='utf-8')
    db = NS(path=tmp_path / 'CreatureSpawns.db')
    args = dict(profile=_profile([_poster_step()]), origin=POSTER,
                map_id=0, spawns=db)
    assert profile_object_givers(telemetry=_telemetry(level=1), **args) == ()
    assert profile_object_givers(telemetry=_telemetry(level=10), **args)[0].entry == 711
