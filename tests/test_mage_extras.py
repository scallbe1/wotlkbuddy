"""The operator 20261229: 'mana shield is a useful skill, so is conjure mana gem, evocation, remove curse'."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import crowd_control, mage_extras as X
from wotlkbuddy.live.potion_telemetry import PotionStack


@pytest.fixture(autouse=True)
def fresh_memory(monkeypatch):
    monkeypatch.setattr(X, '_next', {})
    monkeypatch.setattr(X, '_asked', {('me', s): (True, 0.) for s in X.SPELLS})
    monkeypatch.setattr(crowd_control, 'others_on_him', lambda *_: ())


class Game:
    """Every spell in `works` does what it says; time passes with every look."""

    def __init__(self, works=tuple(X.SPELLS), in_combat=True, health=600, mana=2000, auras=(), on_target=(), **kw):
        self.said, self.typed, self.clock, self.works, self.channel = [], [], 0., works, 0
        stacks = kw.pop('stacks', ())
        target = NS(dead=False, health=500, max_health=600, attacks_player=True, entry_id=1, reaction=2, attackable=True)
        self.state = NS(
            truncated=False, player=NS(guid='me', level=30, dead=False, in_combat=in_combat, health=health,
                                       max_health=665, target_guid='t'),
            resources=NS(mana=mana, max_mana=2253, free_bag_slots=9, class_token='MAGE'), combat_target=target,
            player_auras=tuple(auras), target_auras=tuple(on_target), action_spells=(), current_cast_remaining_ms=None,
            fireball_cast_remaining_ms=None, target_cast=None, player_curse=None, swimming=False,
            mage_supplies=NS(water_count=3), merchant_open=False, loot_open=False, trainer_open=False,
            potion_inventory=NS(bag_complete=True, uses_mana=True, stacks=tuple(stacks)))
        vars(self.state).update(kw)

    def chat(self, command):
        self.typed.append(command)
        spell = command.split('] ')[-1].removeprefix('/cast ')
        s = self.state
        if spell == 'Evocation' and spell in self.works:
            self.channel = 4
        elif spell == 'Conjure Mana Gem' and spell in self.works:
            s.potion_inventory = NS(bag_complete=True, uses_mana=True, stacks=(PotionStack(0, 9, 5514, 1, 23, True),))
        elif command.startswith('/use'):
            s.resources.mana += 400
        elif spell in self.works:
            s.resources.mana -= 100
            s.player_curse = None if spell == 'Remove Curse' else s.player_curse
            s.player_auras += (spell,) if spell in ('Mana Shield', 'Fire Ward', 'Frost Ward', 'Ice Block') else ()

    def fresh(self, state, delay=.1):
        self.clock += delay
        if self.channel and delay >= .5 and int(self.clock) % 2 == 0:
            self.channel -= 1
            self.state.resources.mana = min(2253, self.state.resources.mana+338)
        if 'Ice Block' in self.state.player_auras and self.clock > 10:
            self.state.player_auras = ()
        return self.state

    def beat(self):
        return X.before_beat(self.state, driver=self, fresh=self.fresh, log=self.said.append, now=lambda: self.clock)

    def rest(self, goal=.9):
        return X.before_drinking(self.state, goal, driver=self, fresh=self.fresh, log=self.said.append,
                                 now=lambda: self.clock)


@pytest.mark.parametrize('health,mana,frozen,cast', [
    (350, 2000, (), True), (600, 2000, (), False), (350, 700, (), False), (350, 2000, ('Frost Nova',), False)])
def test_mana_shield_when_he_is_being_hit_and_has_the_mana(health, mana, frozen, cast):
    game = Game(health=health, mana=mana, on_target=frozen)
    game.beat()
    assert ('/cast Mana Shield' in game.typed) is cast
    game.beat()
    assert game.typed.count('/cast Mana Shield') == cast       # it is up: not again


def test_one_that_does_nothing_is_not_tried_every_beat():
    game = Game(works=(), health=350)
    for _ in range(5):
        game.beat()
    assert game.typed.count('/cast Mana Shield') == 1


def test_a_curse_comes_off_in_a_fight_and_at_rest():
    game = Game(player_curse='Curse of Weakness')
    game.beat()
    assert game.typed == ['/cast [target=player] Remove Curse'] and game.said == ['Removed Curse of Weakness']
    X._next.clear()
    game = Game(player_curse='Curse of Weakness', in_combat=False)
    game.rest()
    assert game.typed == ['/cast [target=player] Remove Curse']


def test_the_mana_gem_in_a_fight_at_half_mana_once_in_two_minutes():
    game = Game(mana=1000, stacks=(PotionStack(0, 9, 5514, 1, 23, True), PotionStack(0, 8, 2455, 1, 1, True)))
    game.beat()
    assert game.typed == ['/use 0 9'] and game.state.resources.mana == 1400
    game.state.resources.mana = 900
    game.beat()
    assert game.typed == ['/use 0 9']


def test_a_gem_is_made_at_rest_only_when_he_has_none():
    make = lambda g: X.make_gem(g.state, driver=g, fresh=g.fresh, log=g.said.append, now=lambda: g.clock)
    game = Game(in_combat=False)
    make(game), make(game)
    assert game.typed == ['/cast Conjure Mana Gem'] and game.said == ['Made a mana gem']
    dry = Game(in_combat=False, mana=600)
    make(dry)
    assert dry.typed == []


def test_evocation_nearly_dry_at_rest_and_behind_a_sheep():
    game = Game(in_combat=False, mana=400)
    assert game.rest().resources.mana > 1500 and game.typed == ['/cast Evocation']
    game.state.resources.mana = 400
    game.rest()
    assert game.typed == ['/cast Evocation']            # eight minutes between two
    X._next.clear()
    assert Game(in_combat=False, mana=1500).rest() and Game(mana=400).beat()
    sheep = Game(mana=400, on_target=('Polymorph',))
    sheep.beat()
    assert '/cast Evocation' in sheep.typed
    X._next.clear()
    awake = Game(mana=400)
    awake.beat()
    assert awake.typed == []


def test_a_ward_against_the_school_being_cast():
    for casting, spell in (('Fireball', 'Fire Ward'), ('Frostbolt', 'Frost Ward'), ('Lightning Bolt', None)):
        X._next.clear()
        game = Game(target_cast=(casting, 1500, True))
        game.beat()
        assert game.typed == ([f'/cast {spell}'] if spell else [])


def test_ice_block_only_as_the_last_way_out(monkeypatch):
    from wotlkbuddy.combat import mage_tactics
    monkeypatch.setattr(mage_tactics, 'nova_ready', lambda *_: None)
    game = Game(health=100)
    game.beat()
    assert game.typed == ['/cast Ice Block'] and game.clock >= 10 and game.state.player_auras == ()
    X._next.clear()
    potion = Game(health=100, stacks=(PotionStack(0, 1, 858, 5, 3, True),))
    potion.beat()
    assert '/cast Ice Block' not in potion.typed


def test_he_asks_the_spellbook_once(monkeypatch):
    monkeypatch.setattr(X, '_asked', {})
    game, typed = Game(in_combat=False), []

    def chat(command):
        typed.append(command)
        name = command.removeprefix('/wbtability ')
        game.state.spellbook_diagnostic = NS(name=name, status='NO_MATCH' if name == 'Ice Block' else 'OK')
    for _ in range(2):
        X.ask_spellbook_once(capture=lambda: game.state, driver=NS(chat=chat), log=game.said.append,
                             sleep=lambda _: None, now=lambda: 0.)
    assert len(typed) == len(X.SPELLS) and X.knows(game.state, 'Evocation') and not X.knows(game.state, 'Ice Block')


def test_the_chat_takes_every_command_he_types():
    from wotlkbuddy.questing import interaction
    driver = interaction.KeyboardQuestInput.__new__(interaction.KeyboardQuestInput)
    driver._tap = lambda *_, **__: None
    for spell in X.SPELLS:
        driver.chat('/cast [target=player] Remove Curse' if spell == 'Remove Curse' else '/cast '+spell)
        driver.chat('/wbtability '+spell)


def test_the_addon_names_the_curse_and_lists_the_gems():
    from pathlib import Path
    from wotlkbuddy.live import potion_telemetry as P
    lua = (Path(__file__).resolve().parents[1]/'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua').read_text('utf-8')
    assert all(f'[{item}]=4' in lua for item in P.MANA_GEMS) and "appendLine('CU\\t'" in lua
    seen = P.parse_potion_rows(['PH\t1\t0\t1\t1', 'PB\t0\t9\t5514\t1\t23\t1'])
    assert seen.stacks[0].item == 5514


def test_the_curse_row_is_read():
    from dataclasses import dataclass
    from wotlkbuddy.live.bandage_telemetry import with_bandage_status

    @dataclass
    class Seen:
        rows: bytes
        recently_bandaged: bool = None
        player_curse: str = None
    read = with_bandage_status(lambda data, sequence: Seen(data))
    assert read(b'A\t1\nBF\t0\nCU\tCurse of Weakness\nZ\t1\n', 1) == Seen(b'A\t1\nZ\t1\n', False, 'Curse of Weakness')
    assert read(b'BF\t1\n', 1).player_curse is None
