from types import SimpleNamespace as NS
from wotlkbuddy.questing.journal_deferrals import audit_deferrals

def test_delivery_deferrals_are_global_and_expire():
    q=NS(quest_id=7,title='Old zone quest',complete=True)
    state=NS(player=NS(guid='a',level=15),quests=[q])
    args=NS(_quest_deferrals={},_delivery_deferrals={('a',7):100,('b',7):100})
    report={}
    log=[]
    assert audit_deferrals(args,state,report,log.append,now=lambda:50)==[
        {'quest_id':7,'title':'Old zone quest','kind':'delivery','retry_in_seconds':50}]
    assert not audit_deferrals(args,state,report,log.append,now=lambda:101)
    assert ('a',7) not in args._delivery_deferrals
    assert ('b',7) in args._delivery_deferrals
    assert any('cooldown cleared' in line for line in log)


def test_a_hand_in_the_plan_keeps_for_later_is_listed(monkeypatch):
    """Live 20261230-064402: KeyError ('0x...', 1432) ended the run at once, twice."""
    from wotlkbuddy.questing import leveling_plan
    monkeypatch.setattr(leveling_plan, '_active', [leveling_plan.load(leveling_plan.PLANS/'Undead Mage.xml')])
    state=NS(player=NS(guid='a',level=30),quests=[NS(quest_id=1432,title='Alliance Relations',complete=True)])
    for memory in ({}, None):
        log=[]
        rows=audit_deferrals(NS(_quest_deferrals={},_delivery_deferrals=memory),state,{},log.append,now=lambda:50)
        assert rows[0]['kind']=='delivery' and rows[0]['retry_in_seconds'] is None and 'Alliance Relations' in log[-1]
