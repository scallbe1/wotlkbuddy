"""Live 20261226-231857: Senani Thunderheart takes one The Ashenvale Hunt (235) and offers another (6383)."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.codec import AvailableQuestOption, QuestDialog, QuestMenuOption, QuestRecord, parse_payload
from wotlkbuddy.questing import gear_review, local_offers
from wotlkbuddy.questing.dialog_cleanup import dismiss_quest_dialog
from wotlkbuddy.questing.npc_service_turnin import turnin_ready_quests_at_npc
from wotlkbuddy.questing.profile import OrderStep, QuestingProfile
from wotlkbuddy.questing.quest_offers import accept_npc_offers
from wotlkbuddy.questing.turnin import turnin_profile_quest

NAME, TITLE, NPC, HELD, OFFERED = 'Senani Thunderheart', 'The Ashenvale Hunt', 12696, 235, 6383
GUID = '0xF130003198000001'


def profile(*, takes=True):
    here = dict(npc_name=NAME, world_position=Vec3(0, 0, 0))
    steps = ((OrderStep('turnin', HELD, TITLE, NPC, **here),) if takes else ())+(OrderStep('pickup', OFFERED, TITLE, NPC, **here),)
    return QuestingProfile('Mage', '', (), (), steps, 0, 0, ())


class Client:
    """The two quests behave as in the game: his in the menu's active list, the other among the offers."""
    def __init__(self, panel=None):
        self.seq, self.held, self.done, self.sent, self.panel = 0, True, {}, [], panel or 'none'

    emergency_stop_requested = staticmethod(lambda: False)
    wow_is_foreground = staticmethod(lambda: True)

    def interact(self): self.panel = 'gossip'

    def chat(self, text):
        self.sent.append(text)
        if text == '/click GossipTitleButton1': self.panel = OFFERED
        elif text == '/click GossipTitleButton2': self.panel = HELD
        elif 'Close' in text: self.panel = 'none'
        elif text == '/run GetQuestReward(0)':
            self.done[self.panel], self.panel = True, 'none'
            self.held = self.held and not self.done.get(HELD)

    def capture(self):
        self.seq += 1
        s = parse_payload(f'P\tArlan\tp\t25\t495\t495\t0\t0\t0\t0\t0\t0\tZone\t{GUID}\t{NAME}'.encode(), self.seq)
        menu = self.panel == 'gossip'
        return replace(
            s, resources=NS(class_token='MAGE', race_token='Scourge', money_copper=1, free_bag_slots=9), reward_choices=(),
            quests=(QuestRecord(HELD, 20, True, TITLE, ()),) if self.held else (),
            dialog=QuestDialog(self.panel, 0) if isinstance(self.panel, str) else QuestDialog('reward', 0, TITLE, 0, 0),
            quest_menu=(QuestMenuOption('gossip', 1, True, TITLE, 2),) if menu and self.held else (),
            available_quest_menu=(AvailableQuestOption('gossip', 1, TITLE, 1),) if menu and OFFERED not in self.done else (),
            quest_completions=tuple((q, self.done.get(q, False)) for q in (HELD, OFFERED)))


@pytest.fixture
def sweep(monkeypatch):
    giver = NS(name=NAME, entry=NPC, distance=1., position=Vec3(0, 0, 0), source='profile', role='quest')
    where = NS(position=Vec3(0, 0, 0), map_id=1)
    for waits in (accept_npc_offers, dismiss_quest_dialog, turnin_profile_quest, turnin_ready_quests_at_npc):
        monkeypatch.setitem(waits.__kwdefaults__, 'sleep', lambda s: None)
    monkeypatch.setattr(local_offers, 'nearby_profile_quest_givers', lambda **k: [giver])
    monkeypatch.setattr(local_offers, 'profile_object_givers', lambda **k: [])
    monkeypatch.setattr('wotlkbuddy.questing.offer_memory.offer_context', lambda *a, **k: None)
    monkeypatch.setattr(local_offers, 'show_activity_priority', lambda *a, **k: None)
    monkeypatch.setattr('wotlkbuddy.questing.realm_profile.eligible_giver_ids', lambda *a: None)
    monkeypatch.setattr(gear_review, 'review_change', lambda before, after, **k: (after, None))

    def run(client, prof):
        said = []
        monkeypatch.setattr(local_offers, 'visit_npc', lambda **k: client.capture())
        got = local_offers.collect_profile_offers(
            profile=prof, location=lambda: (client.capture(), where), cap=client.capture, driver=client, nav=None, db=None,
            pid=1, hud=Mock(), set_native_status=Mock(), log=said.append, memory={}, now=lambda: 100.)
        return got, said
    return run


@pytest.mark.parametrize('panel', [None, OFFERED])
def test_he_hands_his_in_first_and_then_takes_the_other(sweep, panel):
    """Also with the offered one's panel left open, as it stood when the run ended."""
    client = Client(panel)
    got, said = sweep(client, profile())
    assert client.done == {HELD: True, OFFERED: True} and NAME in got, said     # the hand-in takes the follow-up itself
    picks = [c for c in client.sent if 'Title' in c or 'Reward' in c]
    assert picks == ['/click GossipTitleButton2', '/run GetQuestReward(0)', '/click GossipTitleButton1', '/run GetQuestReward(0)']


def test_an_offer_he_cannot_verify_does_not_end_the_cycle(sweep):
    client = Client()
    got, said = sweep(client, profile(takes=False))
    assert got == {NAME: ()} and not client.done and client.panel == 'none'
    assert any('going on with his other quests' in line for line in said)
