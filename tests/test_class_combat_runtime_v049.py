"""Class-aware combat, hotbar and talent runtime regressions without WoW input."""
from dataclasses import replace
import unittest

from test_horde_combat_v019 import snap
from wotlkbuddy.combat.runtime import selected_action
from wotlkbuddy.combat.character import progress_dps_talents
from wotlkbuddy.live.codec import (
    ActionSpell, ObservedBarSpell, SpellBookProbe, TalentProbe, CombatTarget, parse_payload)


GUID='0x000000000000025F'


def state(cls='MAGE', actions=(), buffs=(), debuffs=()):
    s=snap()
    t=CombatTarget(1504,40,60,False,True,True,True,3)
    return replace(s,
        resources=replace(s.resources,class_token=cls),
        combat_target=t,
        player_auras=tuple(buffs),target_auras=tuple(debuffs),
        action_spells=tuple(actions))


class PlannerRuntimeTests(unittest.TestCase):
    def test_mage_prefers_the_harder_bolt_and_finishes_with_fire_blast(self):
        actions=(
            ActionSpell(1,2136,'Fire Blast',True,True,0),
            ActionSpell(2,116,'Frostbolt',True,True,0),
            ActionSpell(3,133,'Fireball',True,True,0),
        )
        healthy=state(actions=actions)
        # Operator (20261213): Fire Blast is the finisher, not a filler.
        # Rank 1 Frostbolt out-damages rank 1 Fireball per second (bolt_choice).
        self.assertEqual(selected_action(healthy).name,'Frostbolt')
        low=replace(healthy,combat_target=replace(healthy.combat_target,health=12))
        self.assertEqual(selected_action(low).name,'Fire Blast')
        waiting=(replace(actions[0],cooldown_ms=2000),)+actions[1:]
        self.assertEqual(selected_action(replace(low,action_spells=waiting)).name,'Frostbolt')

    def test_priest_dot_and_direct_damage_are_class_policies(self):
        actions=(
            ActionSpell(1,589,'Shadow Word: Pain',True,True,0),
            ActionSpell(2,585,'Smite',True,True,0),
        )
        self.assertEqual(selected_action(state('PRIEST',actions)).name,
                         'Shadow Word: Pain')
        self.assertEqual(selected_action(state('PRIEST',actions,
                           debuffs=('Shadow Word: Pain',))).name,'Smite')
        self.assertIsNone(selected_action(state('MAGE',actions)))

    def test_unverified_range_cooldown_or_no_hostile_is_not_ready(self):
        actions=(ActionSpell(2,116,'Frostbolt',True,None,0),)
        self.assertIsNone(selected_action(state(actions=actions)))
        a=replace(actions[0],in_range=True,cooldown_ms=800)
        self.assertIsNone(selected_action(state(actions=(a,))))
        snap0=state(actions=(replace(a,cooldown_ms=0),))
        self.assertIsNone(selected_action(replace(snap0,
            combat_target=replace(snap0.combat_target,reaction=4,attacks_player=False))))
        self.assertIsNone(selected_action(replace(snap0,
            current_cast_name='Frostbolt',current_cast_remaining_ms=700)))


class HotbarGame:
    def __init__(self):
        self.seq=0
        self.requested=''
        self.actions=[]
        self.commands=[]
        self.available={'Fireball':(3,133)}
        self.empty=1
        self.focus=True
    def wow_is_foreground(self):return self.focus
    def emergency_stop_requested(self):return False
    def sleep(self,_):pass
    def chat(self,cmd):
        self.commands.append(cmd)
        if cmd.startswith('/wbtability '):
            self.requested=cmd[len('/wbtability '):]
    def capture(self):
        self.seq+=1
        s=state(actions=self.actions)
        book=self.available.get(self.requested)
        return replace(s,sequence=self.seq,
            empty_action_slot=self.empty,
            actionbar_inspected=True,
            observed_bar_spells=tuple(
                ObservedBarSpell(a.slot,a.spell_id,a.name,True)
                for a in self.actions),
            spellbook_probe=(SpellBookProbe(book[0],book[1],self.requested)
                             if book else None))


class TalentGame:
    def __init__(self, cls='MAGE', learned=0, can=True):
        self.cls=cls
        self.rank=learned
        self.points=2
        self.learnable=can
        self.request=''
        self.commands=[]
        self.seq=0
    def wow_is_foreground(self):return True
    def emergency_stop_requested(self):return False
    def sleep(self,_):pass
    def chat(self, cmd):
        self.commands.append(cmd)
        if cmd.startswith('/wbttalent '):self.request=cmd[len('/wbttalent '):]
    def learn_verified_talent(self,tree,index):
        self.commands.append(('learn',tree,index))
        self.rank+=1
        self.points-=1
    def capture(self):
        self.seq+=1
        s=state(self.cls)
        self_class=self.cls
        probe=TalentProbe(3,1,self.rank,5,self.learnable,self.request) if (
            self.request in ('Improved Frostbolt','Spirit Tap')) else None
        return replace(s,sequence=self.seq,
            resources=replace(s.resources,unspent_talent_points=self.points,
                              class_token=self_class),talent_probe=probe)


class TalentRuntimeTests(unittest.TestCase):
    def test_mage_spends_verified_first_talent_point(self):
        game=TalentGame()
        learned=progress_dps_talents(
            capture=game.capture,driver=game,sleep=game.sleep)
        self.assertEqual(learned,('Improved Frostbolt',))
        self.assertIn(('learn',3,1),game.commands)
        self.assertEqual((game.rank,game.points),(1,1))

    def test_priest_uses_independent_build(self):
        game=TalentGame(cls='PRIEST')
        learned=progress_dps_talents(
            capture=game.capture,driver=game,sleep=game.sleep)
        self.assertEqual(learned,('Spirit Tap',))

    def test_unlearnable_talent_never_spends(self):
        game=TalentGame(can=False)
        learned=progress_dps_talents(
            capture=game.capture,driver=game,sleep=game.sleep)
        self.assertEqual(learned,())
        self.assertFalse(any(isinstance(c,tuple) for c in game.commands))

    def test_old_addon_no_talent_observation_never_spends(self):
        game=TalentGame()
        old=game.capture
        def no_probe():return replace(old(),talent_probe=None)
        learned=progress_dps_talents(
            capture=no_probe,driver=game,sleep=game.sleep)
        self.assertEqual(learned,())
        self.assertEqual(game.points,2)

    def test_parser_accepts_generic_combat_and_talent_records(self):
        p=(b'P\tAarr\t'+GUID.encode()+
           b'\t10\t60\t60\t0\t0\t.2\t.3\t2\t12\tDeathknell\t\t\n')
        data=(p+b'AS\t1\t133\tFireball\t1\t1\t0\n'
              b'ES\t3\nSF\t4\t116\tFrostbolt\n'
              b'TL\t3\t2\t1\t5\t1\tImproved Frostbolt\n'
              b'CT\tFireball\t700\nAP\tArcane Intellect\n'
              b'AT\tShadow Word: Pain\n')
        s=parse_payload(data,5)
        self.assertEqual(s.action_spells[0].key,'1')
        self.assertEqual(s.empty_action_slot,3)
        self.assertEqual(s.spellbook_probe.book_index,4)
        self.assertTrue(s.talent_probe.learnable)
        self.assertEqual(s.current_cast_remaining_ms,700)
        self.assertEqual(s.player_auras,('Arcane Intellect',))
        self.assertEqual(s.target_auras,('Shadow Word: Pain',))
        with self.assertRaises(ValueError):
            parse_payload(p+b'AS\t1\t133\tFireball\t1\t1\t0\n'
                          b'ES\t1\n',6)


if __name__=='__main__':
    unittest.main()


def test_a_neutral_creature_hitting_him_is_fought():
    # Live 20261213-231930: two revealed Rift Spawns (neutral) beat Tras to
    # death while Fireball and Frostbolt stood ready unused.
    actions=(ActionSpell(2,116,'Frostbolt',True,True,0),ActionSpell(3,133,'Fireball',True,True,0))
    s=state(actions=actions)
    neutral=replace(s,combat_target=replace(s.combat_target,health=60,reaction=4,attacks_player=False))
    assert selected_action(neutral) is None
    attacking=replace(neutral,combat_target=replace(neutral.combat_target,attacks_player=True))
    assert selected_action(attacking).name=='Frostbolt'


def test_in_a_defensive_fight_the_attackers_colour_does_not_matter():
    # Operator: self-preservation against attacking creatures is priority 2.
    # After Frost Nova a yellow attacker stops swinging for a moment; he still
    # fights it.
    actions=(ActionSpell(2,116,'Frostbolt',True,True,0),)
    s=state(actions=actions)
    rooted=replace(s,combat_target=replace(s.combat_target,health=60,reaction=4,attacks_player=False))
    assert selected_action(rooted) is None
    assert selected_action(rooted,defending=True).name=='Frostbolt'
