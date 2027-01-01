"""GO quest regression: XML source IDs, exact hover and verified progress."""
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest import mock

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.gameobject_quests import (
    next_active_gameobject_quest, execute_gameobject_quest)
from wotlkbuddy.questing.profile import load_questing_profile
from wotlkbuddy.live.codec import (
    QuestRecord, QuestObjective)
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.gameobjects import VisibleGameObject
from wotlkbuddy.live.world_position import WorldPosition
from test_postquest_v021 import snap


BOX_ID=164662
GRAVE_ID=178090
Q_BOX=3902
Q_GRAVE=6395
POS=Vec3(101,200,30)
PLAYER=Vec3(100,200,30)


def profile():
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'Horde'/'starter.xml'
        path.parent.mkdir(parents=True)
        path.write_text("""<HBProfile>
            <Quest Id="3902" Name="Scavenging Deathknell">
              <Objective Type="CollectItem" ItemId="11127" CollectCount="2">
                <CollectFrom><GameObject Name="Equipment Boxes" Id="164662"/></CollectFrom>
                <Hotspots><Hotspot X="101" Y="200" Z="30"/></Hotspots>
              </Objective>
            </Quest>
            <Quest Id="380" Name="Night Web's Hollow">
              <Objective Type="KillMob" MobId="1504" KillCount="8"/>
              <Objective Type="KillMob" MobId="1505" KillCount="5"/>
            </Quest>
            <Quest Id="6395" Name="Marla's Last Wish">
              <Objective Type="UseObject" ObjectId="178090" UseCount="1">
                <Hotspots><Hotspot X="101" Y="200" Z="30"/></Hotspots>
              </Objective>
            </Quest>
            <QuestOrder>
              <Objective QuestId="3902" QuestName="Scavenging Deathknell"
                         Type="CollectItem" ItemId="11127" CollectCount="2"/>
              <Objective QuestId="380" QuestName="Night Web's Hollow"
                         Type="KillMob" MobId="1504" KillCount="8"/>
              <Objective QuestId="380" QuestName="Night Web's Hollow"
                         Type="KillMob" MobId="1505" KillCount="5"/>
              <Objective QuestId="6395" QuestName="Marla's Last Wish"
                         Type="UseObject" ObjectId="178090" UseCount="1"/>
            </QuestOrder></HBProfile>""",encoding='utf8')
        return load_questing_profile(path)


def test_a_cast_is_waited_out_before_it_is_judged():
    """Live 20261228-161552, Gaea Seeds: judged after four seconds, in the middle of planting."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.gameobject_quests import after_the_cast
    clock=[0.]
    def fresh(_state,seconds):
        clock[0]+=seconds
        return NS(current_cast_remaining_ms=max(0,int(5000-clock[0]*1000)) or None)
    assert after_the_cast(None,fresh,.65).current_cast_remaining_ms is None and 5<=clock[0]<5.5
    after_the_cast(None,fresh,.65)
    assert clock[0]<6.2


def test_no_search_with_the_mouse_for_an_object_that_is_gone():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.gameobject_quests import hover_object
    looks=[]
    mouse=NS(move=lambda x,y:looks.append((x,y)))
    seen=NS(mouse_world_name='')
    _,found=hover_object(seen,'Gaea Dirt Mound',mouse=mouse,fresh=lambda s,t:seen,guard=lambda s:None,
                         there=lambda s:False)
    assert not found and len(looks)==4


class FakeNav:
    def ping(self): return True
    def find_path(self,*_): return []


class Game:
    def __init__(self, *,grave=False,remains=1):
        self.grave=grave
        self.count=0
        self.remains=remains
        self.item_id=16333 if grave else 0
        self.hover=''
        self.seq=0
        self.time=0.
        self.clicks=0
        self.targeting=False
        self.commands=[]
        self.nav=FakeNav()
        self.clicked=False
    def now(self): return self.time
    def sleep(self,secs): self.time+=secs
    def emergency_stop_requested(self): return False
    def wow_is_foreground(self): return True
    def chat(self,cmd):
        self.commands.append(cmd)
        if cmd.startswith('/wbttrack '):
            self.item_id=int(cmd.split()[1])
        elif cmd.startswith('/run LootSlot('):
            raise AssertionError('Autoloot case must not issue LootSlot')
        else:
            raise AssertionError(cmd)
    def move(self,x,y):
        self.hover=("Marla's Grave" if self.grave else "Equipment Boxes") if (
            abs(x-.5)<.001 and abs(y-.56)<.001) else ''
    def right_click(self):
        assert self.hover
        self.clicks+=1
        self.count+=1
        if self.grave:
            assert self.remains>0
            self.remains=0
        self.hover=''
    def left_click(self):
        raise AssertionError('No ground-target click requested in verified GO flow')
    def world_position(self,s):
        return 77,WorldPosition(s.player.guid,0,*(
            PLAYER.x,PLAYER.y,PLAYER.z),0.,30)
    def objects(self,s,entry):
        correct=GRAVE_ID if self.grave else BOX_ID
        assert entry==correct
        return (VisibleGameObject(0xF11000000001+self.count,entry,POS),)
    def capture(self):
        self.seq=(self.seq+1)%255
        template=snap()
        title="Marla's Last Wish" if self.grave else 'Scavenging Deathknell'
        qid=Q_GRAVE if self.grave else Q_BOX
        count=(1 if self.grave else 2)
        progress=self.count
        label=("Samuel's Remains Buried" if self.grave else 'Scavenged Goods')
        objective=QuestObjective(1,progress>=count,
                                 'object' if self.grave else 'item',
                                 f'{label}: {progress}/{count}')
        quest=QuestRecord(qid,4,progress>=count,title,(objective,))
        return replace(template,sequence=self.seq,quests=(quest,),
                       tracked_item_id=self.item_id or None,
                       tracked_item_count=(
                           self.remains if self.grave else self.count)
                           if self.item_id else None,
                       tracked_item_name=(
                           "Samuel's Remains" if self.grave else
                           'Scavenged Goods') if self.item_id else None,
                       mouse_world_name=self.hover,spell_targeting=self.targeting)
    def run(self):
        p=profile()
        goal=next_active_gameobject_quest(p,self.capture(),map_id=0)
        return execute_gameobject_quest(
            goal=goal,pid=77,capture=self.capture,driver=self,
            nav=self.nav,mouse=self,world_position=self.world_position,
            observe_objects=self.objects,sleep=self.sleep,now=self.now,
            max_seconds=900,max_interactions=8)


class GameObjectQuestTests(unittest.TestCase):
    def test_profile_quest_order_and_exact_item_vs_source_object(self):
        p=profile()
        game=Game()
        goal=next_active_gameobject_quest(p,game.capture(),map_id=0)
        self.assertEqual(goal.quest_id,Q_BOX)
        self.assertEqual(goal.item_id,11127)
        self.assertEqual(goal.object_id,BOX_ID)
        self.assertEqual(goal.object_name,'Equipment Boxes')
        grave=Game(grave=True)
        target=next_active_gameobject_quest(
            p,grave.capture(),map_id=0)
        self.assertEqual(target.object_id,GRAVE_ID)
        self.assertEqual(target.object_name,"Marla's Grave")
        self.assertEqual(target.item_id,0)

    def test_collect_two_boxes_using_real_world_hover_and_journal(self):
        game=Game()
        report=game.run()
        self.assertTrue(report.objectives_complete)
        self.assertEqual(report.interactions,2)
        self.assertEqual(report.inventory_count,2)
        self.assertEqual(game.clicks,2)
        self.assertIn('/wbttrack 11127',game.commands)
        self.assertTrue(all('UseItemByName' not in x for x in game.commands))

    def test_uncached_gameobject_item_name_still_observes_numeric_id(self):
        class UncachedFirstItem(Game):
            def capture(self):
                state=super().capture()
                if self.count==0:
                    return replace(state,tracked_item_name=None)
                return state
        game=UncachedFirstItem()
        report=game.run()
        self.assertTrue(report.objectives_complete)
        self.assertEqual(report.inventory_count,2)
        self.assertEqual(game.clicks,2)

        game=Game(grave=True)
        report=game.run()
        self.assertTrue(report.objectives_complete)
        self.assertEqual(report.interactions,1)
        self.assertNotIn('/run UseItemByName(16333)',game.commands)
        self.assertEqual(game.clicks,1)
        self.assertEqual(game.remains,0)

    def test_grave_rejects_unexpected_ground_target_cursor(self):
        game=Game(grave=True)
        game.targeting=True
        with self.assertRaisesRegex(LiveControlError,'spell-targeting cursor'):
            game.run()
        self.assertEqual(game.clicks,0)
        self.assertNotIn('/run UseItemByName(16333)',game.commands)

    def test_grave_without_samuel_remains_is_blocked_without_click(self):
        game=Game(grave=True,remains=0)
        with self.assertRaisesRegex(LiveControlError,'requires source-confirmed'):
            game.run()
        self.assertEqual(game.clicks,0)
        self.assertNotIn('/run UseItemByName(16333)',game.commands)

    def test_mismatch_tooltip_does_not_authorize_mouse_click(self):
        class BadHover(Game):
            def move(self,x,y):
                self.hover='Someone Else'
        game=BadHover()
        with self.assertRaises(LiveControlError):
            game.run()
        self.assertEqual(game.clicks,0)

    def test_unknown_object_with_no_source_name_not_routable(self):
        from wotlkbuddy.questing.object_prerequisites import object_name
        self.assertEqual(object_name(999999),'')


if __name__=='__main__':
    unittest.main()


def test_repeatable_collection_uses_nearest_live_exact_source_outside_hotspots():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.gameobject_quests import eligible_objects
    origin=Vec3(100,200,30)
    goal=NS(object_id=375,objective_type='CollectItem',required_count=10,
            hotspots=(Vec3(170,200,30),))
    near=VisibleGameObject(1,375,Vec3(102,200,30))
    farther=VisibleGameObject(2,375,Vec3(160,200,30))
    wrong=VisibleGameObject(3,376,origin)
    distant=VisibleGameObject(4,375,Vec3(300,200,30))
    observe=lambda *_:(farther,wrong,distant,near)
    world=NS(position=origin)
    assert eligible_objects(goal,None,world,observe,set(),None)==(near,farther)
    assert eligible_objects(goal,None,world,observe,{1},None)==(farther,)
    goal.objective_type='UseObject'
    assert eligible_objects(goal,None,world,observe,set(),None)==(farther,)


def test_visited_pumpkin_does_not_exhaust_whole_hotspot():
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.gameobject_quests import mark_exhausted_hotspots
    goal=NS(object_id=375,objective_type='CollectItem',required_count=10,hotspots=(POS,))
    visited_hotspots=set()
    mark_exhausted_hotspots(goal,(VisibleGameObject(1,375,POS),),{1},visited_hotspots)
    assert not visited_hotspots


def test_incomplete_pumpkin_sweep_is_retryable():
    import pytest
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.gameobject_quests import exhausted_object_search
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    goal=NS(object_id=375,object_name='Tirisfal Pumpkin',objective_type='CollectItem',required_count=10)
    logs=[]
    with pytest.raises(EncounterRouteUnavailable,match='refresh live objects and respawns'):
        exhausted_object_search(goal,(VisibleGameObject(1,375,POS),),{1},set(),6,logs.append)
    assert '6/10' in logs[0] and '1 exact live objects loaded' in logs[0]


class CatalogObjectSourceTests(unittest.TestCase):
    """#279 catalog object sources backstop CollectItem when XML omits them."""

    @staticmethod
    def profile(source=True):
        if source:
            return profile()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'Horde' / 'starter.xml'
            path.parent.mkdir(parents=True)
            path.write_text("""<HBProfile>
            <Quest Id="3902" Name="Scavenging Deathknell">
              <Objective Type="CollectItem" ItemId="11127" CollectCount="2">
                <Hotspots><Hotspot X="101" Y="200" Z="30"/></Hotspots>
              </Objective>
            </Quest>
            <QuestOrder>
              <Objective QuestId="3902" QuestName="Scavenging Deathknell"
                         Type="CollectItem" ItemId="11127" CollectCount="2"/>
            </QuestOrder></HBProfile>""", encoding='utf8')
            return load_questing_profile(path)

    def test_xml_source_wins_and_catalog_is_not_consulted(self):
        game = Game()
        with mock.patch('wotlkbuddy.questing.quest_loot.gameobject_sources_for_item',
                        side_effect=AssertionError('catalog consulted')):
            goal = next_active_gameobject_quest(profile(), game.capture(), map_id=0)
        self.assertEqual(goal.object_id, BOX_ID)
        self.assertFalse(goal.source_from_catalog)

    def test_catalog_supplies_single_named_object(self):
        game = Game()
        with mock.patch('wotlkbuddy.questing.quest_loot.gameobject_sources_for_item',
                        return_value=((164662, 'Equipment Boxes'),)):
            goal = next_active_gameobject_quest(
                self.profile(source=False), game.capture(), map_id=0)
        self.assertEqual(goal.object_id, BOX_ID)
        self.assertEqual(goal.object_name, 'Equipment Boxes')
        self.assertTrue(goal.source_from_catalog)

    def test_ambiguous_or_missing_catalog_keeps_the_gap_contract(self):
        game = Game()
        for value in ((), ((164662, 'Equipment Boxes'), (164663, 'Other Box'))):
            with mock.patch('wotlkbuddy.questing.quest_loot.gameobject_sources_for_item',
                            return_value=value):
                self.assertIsNone(next_active_gameobject_quest(
                    self.profile(source=False), game.capture(), map_id=0))

    def test_bundled_catalog_authorizes_the_real_equipment_boxes(self):
        game = Game()
        goal = next_active_gameobject_quest(
            self.profile(source=False), game.capture(), map_id=0)
        self.assertEqual(goal.object_id, BOX_ID)
        self.assertEqual(goal.object_name, 'Equipment Boxes')
        self.assertTrue(goal.source_from_catalog)
