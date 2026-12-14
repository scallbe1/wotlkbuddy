from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock, call

from wotlkbuddy.live.codec import AvailableQuestOption, QuestDialog, parse_payload
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.npc_followup import accept_followup
from wotlkbuddy.questing.profile import OrderStep, QuestingProfile
from wotlkbuddy.questing.quest_offers import accept_npc_offers

NAME, TITLE, NPC, QID = 'Josef Gregorian', 'Spellfire Robes', 4576, 1962
GUID = '0xF1300011E0000001'
PROFILE = QuestingProfile('Mage','',(),(),(OrderStep('pickup',QID,TITLE,NPC,npc_name=NAME),),0,0,())


def frame(seq, kind, *, completed=False, title=TITLE, money=0, choices=0, qid=0):
    state = parse_payload(f'P\tTras\tp\t19\t377\t377\t0\t0\t0\t0\t0\t0\tZone\t{GUID}\t{NAME}'.encode(),seq)
    menu = (AvailableQuestOption('gossip',1,TITLE,1),) if kind=='gossip' else ()
    dialog = QuestDialog(kind,qid,title,choices,money) if kind=='reward' else QuestDialog(kind,0)
    done = ((1961,True),(QID,True)) if completed else ((1961,True),)
    return replace(state,dialog=dialog,available_quest_menu=menu,quest_completions=done)


class InstantReward(TestCase):
    def setUp(self):
        self.driver = Mock()
        self.driver.emergency_stop_requested.return_value = False
        self.menu = [frame(1,'gossip'),frame(2,'gossip')]
        self.reward = [frame(3,'reward'),frame(4,'reward')]
        self.done = [frame(5,'none'),frame(6,'none',completed=True),frame(7,'none',completed=True)]

    def sweep(self, frames, allowed=(QID,)):
        return accept_npc_offers(npc_name=NAME,npc_id=NPC,capture=Mock(side_effect=frames),
            driver=self.driver,profile=PROFILE,allowed_quest_ids=frozenset(allowed),
            sleep=lambda _:None,now=lambda:0.,accept_existing_detail=True)

    def test_gathering_materials_to_spellfire_robes(self):
        capture = Mock(side_effect=self.menu+self.reward+self.done)
        ids = accept_followup(PROFILE,self.menu[0],NPC,NAME,1961,capture=capture,driver=self.driver,
                              sleep=lambda _:None,now=lambda:0.,log=Mock())
        self.assertEqual(ids,(QID,))
        self.assertEqual(self.driver.chat.call_args_list,
                         [call('/click GossipTitleButton1'),call('/run GetQuestReward(0)')])

    def test_sweep_from_closed_panel(self):
        self.assertEqual(self.sweep([frame(1,'none')]+self.reward+self.done),(QID,))
        self.driver.interact.assert_called_once()
        self.driver.chat.assert_called_once_with('/run GetQuestReward(0)')

    def test_already_open(self):
        self.assertEqual(self.sweep(self.reward+self.done),(QID,))
        self.driver.interact.assert_not_called()
        self.driver.chat.assert_called_once_with('/run GetQuestReward(0)')

    def test_wrong_id_title_payment_or_changed_options(self):
        for changes in (dict(qid=1961),dict(title='Other'),dict(money=1),dict(choices=2)):
            with self.subTest(changes=changes), self.assertRaises(LiveControlError):
                self.sweep(self.menu+[self.reward[0],frame(4,'reward',**changes)])
        self.assertNotIn(call('/run GetQuestReward(0)'),self.driver.chat.call_args_list)

    def test_wrong_giver_guid(self):
        changed = replace(self.reward[1],player=replace(self.reward[1].player,target_guid=GUID[:-1]+'2'))
        with self.assertRaises(LiveControlError):
            self.sweep(self.menu+[self.reward[0],changed])
        self.driver.chat.assert_called_once_with('/click GossipTitleButton1')

    def test_missing_server_confirmation_never_retries_reward(self):
        clock = iter(range(100))
        with self.assertRaisesRegex(LiveControlError,'completion unverified'):
            accept_npc_offers(npc_name=NAME,npc_id=NPC,driver=self.driver,profile=PROFILE,
                capture=Mock(side_effect=self.reward+[frame(i,'none') for i in range(5,25)]),
                accept_existing_detail=True,sleep=lambda _:None,now=lambda:next(clock))
        self.driver.chat.assert_called_once_with('/run GetQuestReward(0)')
