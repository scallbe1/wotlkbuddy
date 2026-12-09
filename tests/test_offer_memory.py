from types import SimpleNamespace as NS

from wotlkbuddy.questing.offer_memory import offer_context,restore_offer_checks,save_offer_check
from wotlkbuddy.questing.missed_quests import offer_retry_due


def test_verified_empty_giver_survives_restart_and_expires(tmp_path):
    player=NS(guid='player',name='Test',level=6)
    state=NS(player=player,quests=[NS(quest_id=44)],quest_completions=())
    profile=NS(source_path='profile.xml')
    context=offer_context(profile,state,None,0,root=tmp_path)
    save_offer_check(context,77,wall=lambda:1000.)
    # New process has a different monotonic epoch.
    memo={}
    restore_offer_checks(memo,context,player,40.,wall=lambda:1060.)
    assert not offer_retry_due(memo,player,77,40.)
    assert offer_retry_due(memo,player,77,1780.)
    player.level=7
    changed=offer_context(profile,state,None,0,root=tmp_path)
    restore_offer_checks(memo,changed,player,41.,wall=lambda:1061.)
    assert offer_retry_due(memo,player,77,41.)


def test_quest_history_change_invalidates_negative_observation(tmp_path):
    player=NS(guid='p',name='Test',level=6)
    state=NS(player=player,quests=[NS(quest_id=44)],quest_completions=())
    profile=NS(source_path='profile.xml')
    context=offer_context(profile,state,None,0,root=tmp_path)
    save_offer_check(context,77,wall=lambda:1000.)
    memo={}
    restore_offer_checks(memo,context,player,50.,wall=lambda:1010.)
    assert not offer_retry_due(memo,player,77,50.)
    state.quest_completions=((44,True),)
    context=offer_context(profile,state,None,0,root=tmp_path)
    restore_offer_checks(memo,context,player,60.,wall=lambda:1020.)
    assert offer_retry_due(memo,player,77,60.)
