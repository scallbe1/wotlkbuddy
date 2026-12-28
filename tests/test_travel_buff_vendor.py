from types import SimpleNamespace as NS
from wotlkbuddy.questing.merchant import protected_profile_items,safe_sale_candidates
from wotlkbuddy.live.codec import MerchantItem
from wotlkbuddy.questing.recovery_rest import restore_self_buff
from unittest.mock import Mock

def test_completed_quest_item_no_longer_protected_unless_needed_elsewhere():
    obj=NS(kind='CollectItem',entry=123)
    profile=NS(quests=(NS(quest_id=1,objectives=(obj,)),))
    state=NS(quests=(),quest_completions=((1,True),))
    assert protected_profile_items(state,profile)==frozenset()
    state.quest_completions=()
    assert protected_profile_items(state,profile)==frozenset({123})
    state.quest_completions=((1,True),)
    state.quests=(NS(quest_id=1),)
    assert protected_profile_items(state,profile)==frozenset({123})

def test_verified_white_junk_is_sellable_but_quest_protection_remains():
    item=MerchantItem(0,1,123,1,1,8,0,False,'VENDOR_JUNK')
    s=NS(merchant_open=True,merchant_scan_complete=True,resources=object(),truncated=False,
         inventory_sale_scan=False,merchant_items=(item,))
    assert safe_sale_candidates(s,protected_item_ids=frozenset())==(item,)
    assert not safe_sale_candidates(s,protected_item_ids=frozenset({123}))

def test_first_aid_cloth_and_bandages_are_never_sold():
    cloth=MerchantItem(0,1,2589,1,1,8,0,False,'INVTYPE_NONE')
    bandage=MerchantItem(0,2,1251,0,1,6,0,False,'INVTYPE_NONE')
    junk=MerchantItem(0,3,61,0,1,4,0,False,'VENDOR_JUNK')
    s=NS(merchant_open=True,merchant_scan_complete=True,resources=object(),
         truncated=False,inventory_sale_scan=False,
         merchant_items=(cloth,bandage,junk))
    assert safe_sale_candidates(s,protected_item_ids=frozenset())==(junk,)

def test_intellect_falls_back_to_plain_cast_after_clearing_target():
    d=NS(chat=Mock(),emergency_stop_requested=lambda:False,wow_is_foreground=lambda:True)
    counter=0
    def cap():
        nonlocal counter
        counter+=1
        return NS(sequence=counter,truncated=False,
            player=NS(guid='aarr',dead=False,in_combat=False,target_guid='enemy' if counter==1 else ''),
            resources=NS(mana=200,max_mana=360),
            mage_buffs=NS(intellect_active=counter>=23,armor_active=True))
    s=restore_self_buff(state=cap(),capture=cap,driver=d,name='Arcane Intellect',
                        field='intellect_active',sleep=lambda _:None)
    assert s.mage_buffs.intellect_active


def test_wands_and_daggers_past_what_the_quest_asks_for_are_sold():
    """Live 20261228-074748, Weapons of Choice: one of each wanted, and a slot went to every other one."""
    from wotlkbuddy.questing.merchant import needed_pieces
    wand=lambda slot,item=5092:MerchantItem(1,slot,item,2,1,240,0,False,'INVTYPE_RANGEDRIGHT')
    horn=lambda slot:MerchantItem(1,slot,99,1,5,3,0,False,'VENDOR_JUNK')
    s=NS(merchant_open=True,merchant_scan_complete=True,resources=object(),truncated=False,inventory_sale_scan=False,
         merchant_items=(wand(1),wand(2),horn(3),wand(4),horn(5),wand(6,5093)),quests=(),quest_completions=())
    profile=NS(quests=(NS(quest_id=893,objectives=tuple(NS(kind='CollectItem',entry=i,count=1) for i in (5092,5093,99))),))
    needed=needed_pieces(s,profile)
    assert needed=={5092:1,5093:1,99:1}
    sold=safe_sale_candidates(s,protected_item_ids=protected_profile_items(s,profile),needed=needed)
    assert sold==(wand(2),wand(4))          # and never what comes in stacks
    assert not safe_sale_candidates(s,protected_item_ids=protected_profile_items(s,profile))
