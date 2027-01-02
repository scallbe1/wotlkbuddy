"""Live 20270102-000545: 'Well he just pulled 7 at once.' He stood and cast Frostbolt until he was dead."""
from dataclasses import replace
from math import hypot
from types import SimpleNamespace as NS

import pytest

from test_blink import Road
from wotlkbuddy.combat import break_off as b
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import world_travel
from wotlkbuddy.live.codec import ActionSpell
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import lost_fights
from wotlkbuddy.questing.encounter import Enemy

HOME = Vec3(30, 18, 140)
WALK = world_travel.follow_world_path


def mob(i, x, y, health=300, entry=11910):
    return Enemy(f'm{i}', entry, 'Grimtotem Ruffian', Vec3(x, y, 140), 14, 'normal', health, on_him=True)


class Fight(Road):
    """They let him go sixty yards from their camp."""

    def __init__(self, mobs, *, health=377, lets_go=60., way=True, clear=True):
        super().__init__()
        self.mobs, self.hp, self.lets_go, self.nova, self.novas = mobs, health, lets_go, 0, []
        self.driver = NS(
            keyboard=self, direct_path_clear=lambda a, c: clear, linked_fight=None,
            awareness=NS(survey=lambda s, w, probe=False: (s, self.mobs, ())),
            combat_position=lambda s: self.glance(s, 0)[0], fast_travel_observe=self.glance,
            combat_way=(lambda a, c: [a, c]) if way else (lambda a, c: ()),
            emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
            cast_frost_nova=lambda s, spell: self.novas.append(self.x))
        self.blink = (None, self.cast)

    def state(self, *_):
        seen, _ = super().sample()
        fighting = hypot(self.x-HOME.x, self.y-HOME.y) < self.lets_go
        player = replace(seen.player, in_combat=fighting, health=self.hp, max_health=377, target_guid='m0')
        nova = ActionSpell(7, 122, 'Frost Nova', True, None, 0)
        target = NS(dead=False, attacks_player=True, health=self.mobs[0].health, entry_id=self.mobs[0].entry)
        return replace(seen, player=player, action_spells=(*seen.action_spells, nova), combat_target=target)

    def go(self, monkeypatch):
        monkeypatch.setattr(world_travel, 'follow_world_path', lambda *a, **k: WALK(
            *a, **k, now=lambda: self.time, sleep=self.sleep))
        return b.break_off(self.state(), driver=self.driver, fresh=self.state, log=self.notes.append)


@pytest.fixture(autouse=True)
def alone(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.navigation.crowd_model.Crowd',
                        lambda *a, **k: NS(fights=lambda points: {i for i, p in enumerate(points) if p.x > 60}))
    monkeypatch.setattr('wotlkbuddy.questing.ward.current', lambda: None)
    lost_fights._PACKS.clear()


FOUR = (mob(0, 18, 18), mob(1, 15, 22), mob(2, 40, 18, entry=11911), mob(3, 44, 30, entry=11911))


def test_four_on_him_and_he_runs_until_they_let_him_go(monkeypatch):
    fight = Fight(FOUR)
    with pytest.raises(LiveControlError, match='Unsafe encounter: 4 came and he ran clear'):
        fight.go(monkeypatch)
    assert hypot(fight.x-HOME.x, fight.y-HOME.y) >= 60 and fight.x < 60, 'not through the next camp'
    assert len(fight.novas) == 1 and fight.hops, 'Frost Nova first, and Blink on the way'
    assert fight.time < 14 and not fight.held
    assert fight.blink[1] == fight.cast and fight.blink[0] is None, 'the road Blink is back'
    packs = lost_fights._PACKS[fight.guid, fight.state().player.level]
    assert packs == [frozenset({'m0', 'm1', 'm2', 'm3'})]


@pytest.mark.parametrize('mobs,health', [
    (FOUR[:2], 377),                                                    # two are a fight
    (FOUR[:2], 120),                                                    # and the root and the bandage are for that
    (tuple(replace(m, health=150) for m in FOUR[:3]), 377),             # three that are nearly down
])
def test_a_fight_he_wins_he_fights(monkeypatch, mobs, health):
    fight = Fight(mobs, health=health)
    assert fight.go(monkeypatch).player.in_combat and not fight.keys and not fight.novas


def test_still_followed_he_fights_on_from_there_and_may_run_again(monkeypatch):
    fight = Fight(FOUR, lets_go=900.)
    assert fight.go(monkeypatch).player.in_combat
    assert any('still followed' in n for n in fight.notes)
    assert getattr(fight.driver, 'no_way_until', 0) == 0
    before = fight.x
    fight.go(monkeypatch)
    assert fight.x != before


def test_no_way_out_is_said_once_and_he_fights(monkeypatch):
    fight = Fight(FOUR, way=False)
    fight.go(monkeypatch), fight.go(monkeypatch)
    assert sum('no way out' in n for n in fight.notes) == 1 and not fight.keys


def test_he_does_not_leave_the_one_he_escorts(monkeypatch):
    monkeypatch.setattr('wotlkbuddy.questing.ward.current', lambda: NS(entry=1))
    fight = Fight(FOUR)
    fight.go(monkeypatch)
    assert not fight.keys
