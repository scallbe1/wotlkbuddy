from dataclasses import replace
from types import SimpleNamespace
import pytest
from test_mage_sustain_threat_v041 import FakeSupplies
from wotlkbuddy.questing.sustain import maintain_mage_supplies
from wotlkbuddy.questing.recovery_rest import recover_and_buff
from wotlkbuddy.live.control import LiveControlError

GUID='0x000000000000025F'

def test_new_water_consumed_before_food_conjuration():
    g=FakeSupplies()
    state=maintain_mage_supplies(capture=g.capture,driver=g,sleep=g.sleep,
        mana_goal=.85,health_goal=.90,restock=False)
    assert g.commands[:2]==['/cast Conjure Water','/use 0 1']
    assert g.commands.index('/use 0 1')<g.commands.index('/cast Conjure Food')
    assert state.resources.mana>=80

def test_existing_water_consumed_before_any_optional_restock():
    g=FakeSupplies()
    g.water=3
    maintain_mage_supplies(capture=g.capture,driver=g,sleep=g.sleep,mana_goal=.85,restock=True)
    assert g.commands[0]=='/use 0 1'

def test_full_resources_dont_require_food_or_water_reserve_after_resurrection():
    g=FakeSupplies()
    g.hp=60
    g.mana=100
    s=g.capture()
    s=replace(s,mage_buffs=None)
    where=SimpleNamespace(position=object(),map_id=0)
    result=recover_and_buff(initial=s,sample=lambda:(s,where),driver=g,nav=None,
        read_hazards=lambda *_:(),sleep=g.sleep)
    assert result==s and not g.commands

def test_recovery_resumes_questing_while_the_meal_is_healing():
    # Food keeps healing while he walks, so a safe spot is not worth holding
    # for the full 24 seconds once health, mana and buffs are otherwise fine.
    from time import monotonic
    g=FakeSupplies(food_learnt=False)
    g.hp=45
    g.mana=100
    s=replace(g.capture(),mage_buffs=None)
    where=SimpleNamespace(position=object(),map_id=0)
    g.mage_supply_healing={(GUID,'food'):(monotonic(),.40)}
    result=recover_and_buff(initial=s,sample=lambda:(s,where),driver=g,nav=None,
        read_hazards=lambda *_:(),sleep=g.sleep)
    assert result is s
    assert not g.commands


def test_recovery_still_waits_when_nothing_is_healing():
    from time import monotonic
    g=FakeSupplies(food_learnt=False)
    g.hp=45
    g.mana=100
    s=replace(g.capture(),mage_buffs=None)
    where=SimpleNamespace(position=object(),map_id=0)
    g.mage_supply_healing={(GUID,'food'):(monotonic()-120.,.40)}
    with pytest.raises(LiveControlError,match='not restored within recovery budget'):
        recover_and_buff(initial=s,sample=lambda:(s,where),driver=g,nav=None,
            read_hazards=lambda *_:(),sleep=g.sleep)


def test_a_buff_that_empties_the_pool_reattends_to_the_drinks(monkeypatch):
    # Live run: four water/food rounds spent, then Arcane Intellect cost 92 mana
    # and grew the pool from 720 to 825.  The 85% goal moved after the drink
    # budget was gone, so he stood for 25 seconds regenerating 92 mana that one
    # water replaces in eight.  A deficit this loop caused must reopen supplies.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import recovery_rest

    class World:
        def __init__(self):
            self.mana, self.max_mana, self.intellect = 600, 720, False
            self.drinks, self.casts = 0, 0

        def state(self):
            return NS(truncated=False,
                      player=NS(name='Tras', guid=GUID, dead=False, in_combat=False, target_guid='',
                                health=332, max_health=332),
                      resources=NS(mana=self.mana, max_mana=self.max_mana),
                      mage_buffs=NS(knows_frost_armor=True, armor_active=True,
                                    knows_intellect=True, intellect_active=self.intellect),
                      mage_supplies=None)

        def drink(self, **_ignored):
            self.drinks += 1
            if self.drinks > 4:
                # The reserve had water all along; only the budget said otherwise.
                self.mana = int(self.max_mana * .95)
            return self.state()

        def cast(self, **_ignored):
            self.casts += 1
            self.mana -= 92
            self.max_mana = 825
            self.intellect = True
            return self.state()

    world = World()
    monkeypatch.setattr(recovery_rest, 'maintain_mage_supplies', world.drink)
    monkeypatch.setattr(recovery_rest, 'restore_self_buff', world.cast)
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                reclaim_escape_path=(), mage_supply_healing={})
    where = SimpleNamespace(position=object(), map_id=0)
    result = recovery_rest.recover_and_buff(initial=world.state(),
        sample=lambda: (world.state(), where), driver=driver, nav=None,
        read_hazards=lambda *_: (), sleep=lambda _: None)
    assert world.casts == 1
    assert world.drinks == 5, 'the fifth drink is the re-armed one'
    assert result.resources.mana >= .85 * result.resources.max_mana


def test_post_resurrection_reports_exact_focus_loss():
    g=FakeSupplies()
    s=g.capture()
    g.wow_is_foreground=lambda:False
    with pytest.raises(LiveControlError,match='lost foreground focus'):
        recover_and_buff(initial=s,sample=lambda:(s,None),driver=g,nav=None,
            read_hazards=lambda *_:(),sleep=g.sleep)
    assert not g.commands
