from dataclasses import replace
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

from wotlkbuddy.live.codec import AvailableQuestOption, parse_payload
from wotlkbuddy.questing.profile import OrderStep, QuestingProfile
from wotlkbuddy.questing.npc_followup import accept_followup, followup_profile

NAME = 'High Executor Hadrec'
TITLE = 'Next assignment'
NPC = 42


def frame(seq, panel, accepted=False):
    state = parse_payload(f'P\tTras\tplayer\t19\t377\t377\t0\t0\t0\t0\t0\t0\tZone\t0xF13000002A000001\t{NAME}'.encode(),seq)
    dialog = NS(kind=panel, title=TITLE if panel=='detail' else '', quest_id=2 if panel=='detail' else 0)
    menu = (AvailableQuestOption(panel,1,TITLE),) if panel in ('gossip','greeting') else ()
    return replace(state,dialog=dialog,available_quest_menu=menu,
                   quests=(NS(quest_id=2,title=TITLE),) if accepted else ())


class TestFollowup(TestCase):
    def setUp(self):
        self.driver = Mock()
        self.driver.emergency_stop_requested.return_value = False
        self.profile = QuestingProfile('zone','',(),(),(OrderStep('pickup',2,TITLE,NPC,npc_name=NAME),),0,0,())

    def check_frames(self, frames):
        return accept_followup(self.profile, frames[0], NPC, NAME, 1, capture=Mock(side_effect=frames),
            driver=self.driver, sleep=lambda _:None, now=lambda:0., log=lambda _:None)

    def test_reopen_closed_then_select_gossip_and_verify_in_journal(self):
        result = self.check_frames([frame(1,'none'),frame(2,'gossip'),frame(3,'gossip'),
            frame(4,'detail'),frame(5,'detail'),frame(6,'none',True),frame(7,'none',True)])
        self.assertEqual(result,(2,))
        self.driver.interact.assert_called_once()
        self.assertEqual([c.args[0] for c in self.driver.chat.call_args_list],
                         ['/run SelectGossipAvailableQuest(1)','/run AcceptQuest()'])

    def test_existing_greeting_without_second_interaction(self):
        result = self.check_frames([frame(1,'greeting'),frame(2,'greeting'),frame(3,'detail'),
            frame(4,'detail'),frame(5,'none',True),frame(6,'none',True)])
        self.assertEqual(result,(2,))
        self.driver.interact.assert_not_called()

    def test_no_reopen_when_already_active(self):
        self.assertEqual(self.check_frames([frame(1,'none',True)]),())
        self.driver.interact.assert_not_called()

    def test_unlock_uses_the_just_completed_id(self):
        catalog = Mock(givers={('creature',NPC):{2}}, records={2:NS(attrib={'title':TITLE})})
        catalog.discovery_eligible.side_effect=lambda rule,state,active,done: 1 in done
        profile = followup_profile(replace(self.profile,steps=()),catalog,frame(1,'none'),NPC,NAME,1)
        self.assertEqual(profile.steps,self.profile.steps)
