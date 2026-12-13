"""Object hand-ins take the follow-up quest the object offers."""
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[1]


def test_an_object_hand_in_takes_the_follow_up_it_offers(monkeypatch):
    # Live 20261213-221914: the Corpse Laden Boat offered the next quest right
    # after The Decrepit Ferry was handed in; nothing took it.
    from dataclasses import replace
    import wotlkbuddy.questing.quest_offers as offers
    from wotlkbuddy.questing.object_rewards import accept_object_followup
    from wotlkbuddy.questing.profile import OrderStep, load_questing_profile
    from wotlkbuddy.questing.turnin import QuestTurninReport
    import test_postquest_v021
    base = load_questing_profile(ROOT/'src/wotlkbuddy/profiles/Horde/Starter/Tirisfal-Glades-1-12.xml')
    boat = OrderStep('pickup', quest_id=439, name='Rot Hide Clues', entry=1593,
                     npc_name='Corpse Laden Boat', giver_type='object')
    profile = replace(base, steps=(boat,))
    snap = test_postquest_v021.snap()
    state = replace(snap, quests=(), dialog=NS(kind='detail', title='Rot Hide Clues', quest_id=439))
    taken = []
    monkeypatch.setattr(offers, 'accept_npc_offers', lambda **kw: taken.append(kw) or (439,))
    step = OrderStep('turnin', quest_id=438, name='The Decrepit Ferry', entry=1593,
                     npc_name='Corpse Laden Boat', giver_type='object')
    report = QuestTurninReport('Tras', 438, 'Corpse Laden Boat', 1593, 'turned_in', 'ok')
    out = accept_object_followup(step, report, profile=profile, capture=lambda: state, driver=None,
                                 log=lambda _: None, wait=lambda _: None)
    assert out.followup_quest_ids == (439,) and taken[0]['object_giver'] is True
