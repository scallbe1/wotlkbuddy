from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, patch

from wotlkbuddy.live.codec import (BagArmor, EquippedArmor, PlayerResources,
    QuestDialog, parse_payload)
from wotlkbuddy.questing.gear_review import review_change
from wotlkbuddy.questing.profile import OrderStep, QuestingProfile
from wotlkbuddy.questing.quest_offers import accept_npc_offers

# Synthetic item IDs and scores. Both inventory types resolve to chest (5).
ROBE = BagArmor(0,3,12345,5,20,15,80,True,'Lesser Spellfire Robes','INT8')
CHEST = EquippedArmor(5,5678,18,50,'Old tunic','INT5')
NAME = 'Josef Gregorian'
TITLE = 'Spellfire Robes'


class GearReview(TestCase):
    def setUp(self):
        self.driver = Mock()
        self.driver.emergency_stop_requested.return_value = False
        self.log = []
        raw = f'P\tTras\tp\t19\t377\t377\t0\t0\t0\t0\t0\t0\tZone\t0xF1300011E0000001\t{NAME}'
        self.before = replace(parse_payload(raw.encode(),1),gear_scan_complete=True,
            resources=PlayerResources(800,900,8,16,100,0,100,'MAGE','Scourge'),
            equipped_armor=(CHEST,),equip_bind_popup=0,loot_sequence=1)
        self.found = replace(self.before,sequence=2,bag_armor=(ROBE,))
        self.verified = replace(self.found,sequence=3)
        self.worn = replace(self.before,sequence=4,equipped_armor=(
            EquippedArmor(5,ROBE.item_id,20,80,ROBE.name,ROBE.stats),))

    def review(self, state, *frames):
        return review_change(self.before,state,capture=Mock(side_effect=frames),
            driver=self.driver,log=self.log.append,sleep=lambda _:None)

    def test_instant_reward_equips_before_returning(self):
        profile = QuestingProfile('Mage','',(),(),(OrderStep('pickup',1962,TITLE,4576,npc_name=NAME),),0,0,())
        reward = replace(self.before,dialog=QuestDialog('reward',0,TITLE,0,0))
        closed = replace(self.before,sequence=3,dialog=QuestDialog('none',0),quest_completions=((1962,True),))
        cap = Mock(side_effect=[reward,replace(reward,sequence=2),closed,
            replace(closed,gear_scan_complete=False),self.found,self.verified,self.worn])
        result = accept_npc_offers(npc_name=NAME,npc_id=4576,capture=cap,driver=self.driver,
            profile=profile,accept_existing_detail=True,sleep=lambda _:None,log=self.log.append)
        self.assertEqual(result,(1962,))
        self.assertEqual([c.args[0] for c in self.driver.chat.call_args_list],
            ['/run GetQuestReward(0)','/wbtequip 0 3 12345 5'])
        self.assertIn('Old tunic',' '.join(self.log))
        self.assertIn('Equipment confirmed in inventory slot 5',self.log)

    def test_loot_and_nearby_loot_use_same_comparison(self):
        from wotlkbuddy.questing import session_inventory as service
        for nearby in (False,True):
            self.setUp()
            cap = Mock(side_effect=[self.verified,self.worn])
            with patch.object(service,'loot_encounter',return_value=replace(self.found,loot_sequence=2)):
                service.bind_encounter_loot(cap=cap,location=Mock(),driver=self.driver,nav=Mock(),pid=1,log=self.log.append)
                loot = self.driver.loot_nearby_corpses if nearby else self.driver.drain_encounter_loot
                self.assertEqual(loot(self.before),self.worn)
                self.driver.chat.assert_called_once_with('/wbtequip 0 3 12345 5')

    def test_explains_lower_score_once(self):
        weak = replace(self.found,bag_armor=(replace(ROBE,score=20),))
        self.review(weak)
        self.review(weak)
        self.assertEqual(len(self.log),1)
        for word in ('chest','Old tunic',ROBE.name,'no improvement'):
            self.assertIn(word,self.log[0])
        self.driver.chat.assert_not_called()

    def test_too_high_level_then_level_up(self):
        low = replace(self.found,player=replace(self.found.player,level=14))
        self.review(low)
        self.assertIn('requires level 15',self.log[0])
        self.assertEqual(self.review(self.found,self.verified,self.worn)[1],(ROBE.item_id,))

    def test_incomplete_scan_retries_then_defers(self):
        incomplete = replace(self.found,gear_scan_complete=False)
        self.review(incomplete,*([incomplete]*8))
        self.assertIn('incomplete', self.log[-1])
        self.driver.chat.assert_not_called()

    def test_combat_defers_until_safe(self):
        self.review(replace(self.found,player=replace(self.found.player,in_combat=True)))
        self.driver.chat.assert_not_called()
        self.assertEqual(self.review(self.found,self.verified,self.worn)[1],(ROBE.item_id,))
