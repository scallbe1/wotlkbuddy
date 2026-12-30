"""Live 20261230-043927: Desolace at level 30, and a lookout route called 'partial'."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import gameobject_quests as gq, leveling_plan
from wotlkbuddy.questing.quest_batching import active_delivery_deferrals, failed_deliveries

CHEST = Vec3(-5036.4, -1830.3, -32.8)


def test_a_way_to_a_lookout_ends_at_the_lookout():
    here, lookout = Vec3(-5255, -2087, -55), Vec3(-5130, -1900, -40)
    world = NS(map_id=1, position=here, x=here.x, y=here.y, z=here.z)
    target, way = gq.object_route(None, world, CHEST, (here, lookout), ())
    assert target == lookout and way == (here, lookout)
    assert gq.object_leg_end([here, lookout], world, target, False) == lookout
    near = Vec3(-5040, -1833, -32.8)
    assert gq.object_route(None, world, CHEST, (here, near), ())[0] == CHEST


def test_the_hand_in_in_desolace_waits_for_its_level(monkeypatch):
    plan = leveling_plan.load(leveling_plan.PLANS/'Undead Mage.xml')
    monkeypatch.setattr(leveling_plan, '_active', [plan])
    at = lambda level: NS(player=NS(guid='me', level=level), quests=(NS(quest_id=1432), NS(quest_id=5062)))
    assert active_delivery_deferrals(NS(), at(30)) == (1432,) and failed_deliveries(NS(), at(30)) == ()
    assert active_delivery_deferrals(NS(), at(32)) == ()
