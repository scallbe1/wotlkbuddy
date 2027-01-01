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


def _fixed_distance_wait(monkeypatch, distance, *, stall_seconds=120., step=1.):
    """A merchant who stays at one distance while he waits, as in live 104158."""
    import wotlkbuddy.questing.patrol_interception as pi
    clock = [0.]
    logs = []
    monkeypatch.setattr(pi, 'nearby_npc',
                        lambda state, where, driver, npc_id: NS(guid='m', position=Vec3(distance, 0, 0)))
    monkeypatch.setattr(pi, 'select_for_interaction', lambda *a, **k: None)

    def sleep(seconds):
        clock[0] += max(step, seconds)

    outcome = pi.wait_for_window(observe=lambda: (NS(player=NS(target_guid='none')), NS(position=Vec3(0, 0, 0))),
                                 capture=lambda: None, driver=None, npc_name='Hamlin Atkins', npc_id=3547,
                                 owner=None, sleep=sleep, now=lambda: clock[0], deadline=1e6, log=logs.append,
                                 open_window=True, stall_seconds=stall_seconds)
    return outcome, clock[0], logs


def test_a_patrol_that_stops_closing_ends_the_wait_early(monkeypatch):
    """Live 20261217-104158: he stood on Hamlin Atkins' route from 1m54 to 17m24
    -- the whole sweep budget for a 66-point route -- targeting him sixty times
    while the merchant never came within interaction range and the log said nothing."""
    outcome, waited, logs = _fixed_distance_wait(monkeypatch, 14.)
    assert outcome is None
    assert waited <= 140., f'a wait that only gives up at the sweep budget wastes the run ({waited:.0f}s)'
    assert any('he is 14 y away' in line for line in logs), logs
    assert 'stopped closing' in logs[-1] and 'closest pass was 14 y' in logs[-1]


def test_a_closing_patrol_is_not_called_a_stall(monkeypatch):
    """An NPC walking closer is not a stall: he gets the whole sweep budget."""
    import wotlkbuddy.questing.patrol_interception as pi
    from wotlkbuddy.questing.npc_patrol import INTERACTION_YARDS
    clock = [0.]
    logs = []
    monkeypatch.setattr(pi, 'nearby_npc', lambda state, where, driver, npc_id:
                        NS(guid='m', position=Vec3(max(INTERACTION_YARDS - 1., 14. - 0.06 * clock[0]), 0, 0)))
    selected = ['none']

    def select(state, *a, **k):
        selected[0] = 'm'
        return NS(player=NS(target_guid='m'))

    def observe():
        return NS(player=NS(target_guid=selected[0])), NS(position=Vec3(0, 0, 0))

    monkeypatch.setattr(pi, 'select_for_interaction', select)
    monkeypatch.setattr(pi, 'open_patrol_window', lambda state, **kwargs: NS(dialog=NS(kind='gossip')))

    def sleep(seconds):
        clock[0] += 25.

    outcome = pi.wait_for_window(observe=observe,
                                 capture=lambda: None, driver=None, npc_name='Hamlin Atkins', npc_id=3547,
                                 owner=None, sleep=sleep, now=lambda: clock[0], deadline=1e6, log=logs.append,
                                 open_window=True, stall_seconds=120.)
    assert outcome is not None and not any('stopped closing' in line for line in logs)


def test_he_walks_up_to_one_who_has_stopped_near_him(monkeypatch):
    """Live 20270101-194754: Lizzarik stood four yards off, selected, and he waited two minutes and left."""
    import wotlkbuddy.questing.patrol_interception as pi
    clock, pos, logs, walked = [0.], [Vec3(40, 0, 0)], [], []
    points = (Vec3(0, 0, 0), Vec3(40, 0, 0), Vec3(80, 0, 0), Vec3(80, 40, 0), Vec3(0, 40, 0))
    seller = NS(guid='seller', position=Vec3(40, 4.2, 0))
    monkeypatch.setattr(pi, 'nearby_npc', lambda state, where, driver, npc_id: seller)
    monkeypatch.setattr(pi, 'open_patrol_window', lambda state, **k: NS(dialog=NS(kind='merchant')))

    def walk(goal, budget):
        walked.append(goal)
        pos[0] = Vec3(40, 2, 0)

    opened = intercept_patrol(points=points, npc_name='Lizzarik', npc_id=3658, owner='owner',
        observe=lambda: (NS(player=NS(guid='owner', target_guid='seller'), sequence=1), NS(position=pos[0])),
        capture=lambda: None, driver=NS(), sleep=lambda s: clock.__setitem__(0, clock[0]+s), now=lambda: clock[0],
        log=logs.append, walk=walk, route_length=lambda a, b: a.distance_to(b), open_window=True)
    assert opened.dialog.kind == 'merchant'
    assert walked == [seller.position]
    assert clock[0] < 5.
    assert not any('walk past' in line for line in logs), 'he is right there'
