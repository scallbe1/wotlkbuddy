from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.patrol_interception import intercept_point, intercept_patrol
from wotlkbuddy.questing.npc_patrol import patrol_intercept_required
from wotlkbuddy.questing.realm_quest_catalog import RealmQuestCatalog


def test_predict_forward_crossing_and_do_not_stop_on_every_sighting():
    points=tuple(Vec3(*p) for p in [(0,0,0),(40,0,0),(80,0,0),(80,40,0),(0,40,0)])
    player=Vec3(48,10,0)
    goal=intercept_point(points,player,Vec3(10,0,0),Vec3(12,0,0),1.,
                         lambda a,b:a.distance_to(b))
    assert goal==points[1]
    assert not patrol_intercept_required(NS(position=Vec3(20,0,0)),
        NS(position=player),goal,player,'intercept')
    assert not patrol_intercept_required(None,NS(position=player),goal,player,'intercept')
    assert patrol_intercept_required(NS(position=Vec3(39,0,0)),
        NS(position=goal),goal,player,'intercept')


def test_wait_at_crossing_then_interact_without_replanning(monkeypatch):
    import wotlkbuddy.questing.patrol_interception as pi
    points=(Vec3(0,0,0),Vec3(40,0,0),Vec3(80,0,0),Vec3(80,40,0),Vec3(0,40,0))
    clock=[0.]
    pos=[Vec3(48,10,0)]
    player=NS(guid='owner',target_guid='moving')
    walked=[]
    interactions=[]
    def observe():
        return NS(player=player,sequence=1),NS(position=pos[0])
    def npc(state,where,driver,npc_id):
        return NS(guid='moving',position=Vec3(min(40,10+clock[0]*2),0,0))
    monkeypatch.setattr(pi,'nearby_npc',npc)
    def open_now(state,**kwargs):
        interactions.append(clock[0])
        return NS(dialog=NS(kind='gossip'))
    monkeypatch.setattr(pi,'open_patrol_window',open_now)
    def sleep(seconds):
        clock[0]+=seconds
    def walk(goal,budget):
        walked.append(goal)
        clock[0]+=4
        pos[0]=goal
    opened=intercept_patrol(points=points,npc_name='Patrol',npc_id=1,owner='owner',
        observe=observe,capture=lambda:observe()[0],driver=NS(),sleep=sleep,
        now=lambda:clock[0],log=lambda _:None,walk=walk,
        route_length=lambda a,b:a.distance_to(b),open_window=True)
    assert opened.dialog.kind=='gossip'
    assert walked==[points[1]]
    assert len(interactions)==1
    assert interactions[0]<15


def test_holiday_quest_is_not_a_permanent_leveling_offer():
    node=ET.fromstring('<Quest id="123" minLevel="1" level="-1" maxLevel="0" raceMask="0" classMask="0" questType="2" disabled="false"><Requirements PrevQuestID="0" NextQuestID="0" ExclusiveGroup="0" QuestSortID="-369"/></Quest>')
    catalog=RealmQuestCatalog({123:node},'test')
    state=NS(player=NS(level=6),resources=NS(race_token='Scourge',class_token='MAGE'),quest_completions=())
    assert not catalog.discovery_eligible(catalog[123],state,set(),set())
