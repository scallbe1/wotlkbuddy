from dataclasses import replace
import pytest
from test_mage_sustain_threat_v041 import FakeSupplies
from wotlkbuddy.questing.sustain import (maintain_mage_supplies,recover_after_encounter,
    SupplyCombatInterrupted)
from wotlkbuddy.live.control import LiveControlError

class Ambush(FakeSupplies):
    def __init__(self):
        super().__init__()
        self.water=3
        self.food=4
        self.combat=False
        self.hp=60
        self.mana=55
        self.defenses=0
        self.interrupted=False
        self.focus=True
    def wow_is_foreground(self):
        return self.focus
    def capture(self):
        s=super().capture()
        return replace(s,player=replace(s.player,in_combat=self.combat),
            mage_buffs=replace(s.mage_buffs,armor_active=True,intellect_active=True))
    def chat(self,command):
        super().chat(command)
        if command in ('/cast Conjure Water','/use 0 1') and not self.interrupted:
            self.interrupted=True
            self.combat=True
            self.mana=45
    def defend(self,state):
        assert state.player.in_combat
        self.defenses+=1
        self.combat=False
        return self.capture()

def test_supply_conjure_interrupt_identified_before_more_input():
    g=Ambush()
    with pytest.raises(SupplyCombatInterrupted):
        maintain_mage_supplies(capture=g.capture,driver=g,sleep=g.sleep)
    assert g.commands==['/cast Conjure Water']

def test_ambush_during_drinking_defends_then_resumes_rest():
    g=Ambush()
    s=recover_after_encounter(initial=g.capture(),capture=g.capture,driver=g,
        defend=g.defend,sleep=g.sleep)
    assert g.defenses==1
    assert not s.player.in_combat
    assert s.resources.mana>=85
    assert g.commands==['/use 0 1','/use 0 1']

def test_focus_loss_is_not_an_aggro_retry():
    g=Ambush()
    g.focus=False
    with pytest.raises(LiveControlError,match='focus'):
        recover_after_encounter(initial=g.capture(),capture=g.capture,driver=g,
            defend=g.defend,sleep=g.sleep)
    assert not g.commands and g.defenses==0


def test_quick_clear_skips_water_even_below_the_mana_floor():
    g=Ambush()  # mana 55/100, full health, no hostile target
    s=recover_after_encounter(initial=g.capture(),capture=g.capture,driver=g,
        defend=g.defend,sleep=g.sleep,quick_clear=True)
    assert not g.commands
    assert not g.defenses
    assert s.resources.mana==55

def test_mana_between_sixty_and_eighty_five_no_longer_sits_to_drink():
    g=Ambush()
    g.mana=70
    s=recover_after_encounter(initial=g.capture(),capture=g.capture,driver=g,
        defend=g.defend,sleep=g.sleep)
    assert not g.commands
    assert s.resources.mana==70

def test_mana_below_sixty_still_drinks_once_and_rides_to_healthy():
    g=Ambush()
    s=recover_after_encounter(initial=g.capture(),capture=g.capture,driver=g,
        defend=g.defend,sleep=g.sleep)
    # The ambush interrupts the first drink; the resumed rest finishes the job.
    assert g.commands.count('/use 0 1')==2
    assert s.resources.mana>=85


def test_fast_multi_enemy_fight_drinks_even_when_mana_above_sixty():
    from wotlkbuddy.combat.encounter_reserve import EncounterReserve
    g=Ambush()
    g.interrupted=True
    g.hp=100
    g.mana=70
    g.encounter_reserve=EncounterReserve(pressure=2)
    s=recover_after_encounter(initial=g.capture(),capture=g.capture,driver=g,
        defend=g.defend,sleep=g.sleep,quick_clear=True)
    assert g.commands.count('/use 0 1')==1
    assert s.resources.mana>=90
