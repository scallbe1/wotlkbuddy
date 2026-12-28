from types import SimpleNamespace as NS
from wotlkbuddy.live.codec import parse_item_quest_starter, TelemetryError
from wotlkbuddy.questing.item_quests import accept_item_quests
import pytest

def test_item_starter_record():
    rows=parse_item_quest_starter(['IQ','0','2','123','456','0','0'],{})
    assert rows[(0,2)]==(0,2,123,456,0,0)
    with pytest.raises(TelemetryError):
        parse_item_quest_starter(['IQ','0','2','123','456','0','0'],rows)

@pytest.mark.parametrize('merchant,detail_id,title,profile_title,expected',[
    (False,456,'Quest from item',None,(456,)),
    (True,456,'Quest from item',None,()),
    (False,999,'Quest from item','Quest from item',()),
    (False,0,'A Letter Undelivered','A Letter Undelivered',(456,)),
    (False,0,'Wrong title','A Letter Undelivered',()),
    (False,0,'Quest from item',None,()),
    (False,0,'','Quest from item',()),
])
def test_item_quest_acceptance(merchant,detail_id,title,profile_title,expected):
    calls=[]
    sequence=[0]
    def capture():
        sequence[0]+=1
        used=any('UseContainerItem' in cmd for cmd in calls)
        accepted='/run AcceptQuest()' in calls
        return NS(sequence=sequence[0],player=NS(guid='owner',dead=False,in_combat=False),
                  truncated=False,merchant_open=merchant,trainer_open=False,loot_open=False,
                  quests=(NS(quest_id=456),) if accepted else (),quest_completions=(),
                  item_quest_starters=() if accepted else ((0,2,123,456,0,0),),
                  dialog=NS(kind='detail' if used and not accepted else 'none',
                            quest_id=detail_id,title=title))
    driver=NS(wow_is_foreground=lambda:True,emergency_stop_requested=lambda:False,chat=calls.append)
    profile=NS(steps=(NS(kind='pickup',entry=123,quest_id=456,name=profile_title),)) if profile_title else None
    assert accept_item_quests(capture=capture,driver=driver,profile=profile,sleep=lambda _:None)==expected
    assert ('/run AcceptQuest()' in calls)==bool(expected)
    if merchant:
        assert not calls


def test_a_quest_no_profile_names_is_known_from_the_realm(monkeypatch):
    """Shadumbra's Head: opened and closed again at every run start, 27 December 2026."""
    from wotlkbuddy.questing.item_quests import expected_item_title
    from wotlkbuddy.questing import quest_items
    from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog
    if not quest_items.CHECKOUT_CATALOG.is_file():
        pytest.skip('realm catalog not present')
    monkeypatch.setattr(quest_items,'_CATALOG',[load_realm_catalog(quest_items.CHECKOUT_CATALOG)])
    state=lambda level: NS(player=NS(level=level),quests=(),quest_completions=())
    assert expected_item_title(None,16304,24,state(27))=="Shadumbra's Head"
    assert expected_item_title(None,16305,24,state(27))==''      # another item
    assert expected_item_title(None,16304,24,state(35))==''      # worth nothing any more
