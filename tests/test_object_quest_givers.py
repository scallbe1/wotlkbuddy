"""Object quest givers (Wanted: Maggot Eye and friends): profile parsing,
candidate discovery, sweep merge, and defer reasons."""
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.horde import local_offers
from wotlkbuddy.horde.npc_catalog import profile_object_givers
from wotlkbuddy.horde.profile import load_horde_profile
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
        profile = load_horde_profile(path)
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


def _sweep(monkeypatch, *, objects, accept):
    state = _telemetry()
    where = NS(position=Vec3(2280., 250., 35.), map_id=0)
    visits = []
    monkeypatch.setattr(local_offers, 'nearby_profile_quest_givers',
                        lambda **kw: [])
    monkeypatch.setattr(local_offers, 'profile_object_givers',
                        lambda **kw: objects)
    monkeypatch.setattr(local_offers, 'visit_npc',
                        lambda **kw: visits.append(kw['npc_id']) or NS(dialog=None))
    monkeypatch.setattr(local_offers, 'accept_npc_offers', accept)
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
