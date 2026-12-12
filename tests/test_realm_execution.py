from types import SimpleNamespace as NS
from xml.etree import ElementTree as ET

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.realm_execution import compile_objectives
from wotlkbuddy.questing.combat import realm_objective_matches


def node(objectives,text='Kill 3 Wolf.',extra=''):
    return ET.fromstring('<Quest><Requirements '+extra+'/><LogDescription>'+text+'</LogDescription><Objectives>'+objectives+'</Objectives></Quest>')


WORLD=NS(map_id=0,position=Vec3(0,0,0))
DB=NS(find=lambda entry,map_id,limit:(NS(position=Vec3(10,0,0)),))


def journal(kind,description):
    return NS(objectives=(NS(kind=kind,description=description,done=False),))


def test_kill_credit_requires_exact_slain_journal():
    q=node('<Objective type="creature_credit" entry="7" count="3" name="Wolf" text=""/>')
    spec=compile_objectives(q,journal('monster','Wolf slain: 0/3'),DB,WORLD)[0]
    assert (spec.kind,spec.entry,spec.count)==('KillMob',7,3)
    assert realm_objective_matches(spec,NS(description='Wolf slain: 2/3'))
    assert not realm_objective_matches(spec,NS(description='Other Wolf slain: 0/3'))
    assert compile_objectives(q,journal('monster','Wolf rescued: 0/3'),DB,WORLD) is None
    assert compile_objectives(q,journal('monster','Wolf slain: 0/4'),DB,WORLD) is None


def test_collect_and_gather_use_exact_catalog_sources(tmp_path):
    obj='<Objective type="collect_item" entry="90" count="2" name="Leaf"><QuestItemAssociation kind="gameobject" entry="12" name="Plant"/></Objective>'
    q=node(obj,'Gather leaves.')
    db=NS(path=tmp_path/'CreatureSpawns.db')
    assert compile_objectives(q,None,db,WORLD) is None
    (tmp_path/'QuestObjectSpawns.realm.tsv').write_text('12\t0\t5\t0\t0\n12\t1\t1\t0\t0\n')
    specs=compile_objectives(q,journal('item','Leaf: 0/2'),db,WORLD)
    assert specs[0].sources[0].entry==12
    assert specs[0].hotspots==(Vec3(5,0,0),)


def test_provided_item_delivery_not_farmed():
    q=node('<Objective type="collect_item" entry="90" count="1" name="Letter"/>','Deliver the letter.', 'StartItem="90" ProvidedItemCount="1"')
    assert compile_objectives(q,None,DB,WORLD)==()
    assert compile_objectives(q,journal('item','Letter: 0/1'),DB,WORLD) is None


def test_hidden_prerequisites_and_scripted_credit_defer():
    assert compile_objectives(node('<Objective type="creature_credit" entry="7" count="3" name="Wolf" text="Rescue Wolf"/>'),None,DB,WORLD) is None
    assert compile_objectives(node('<QuestDropItem entry="99"/><Objective type="creature_credit" entry="7" count="3" name="Wolf"/>'),None,DB,WORLD) is None


def test_a_distant_object_source_in_another_zone_is_planned(tmp_path):
    """Live: The Lich's Identity's book in Gunther's Books lies ~2600y from
    Silverpine; the old 600y object radius left the quest unplanned."""
    obj=('<Objective type="collect_item" entry="2833" count="1" name="The Lich\'s Spellbook">'
         '<QuestItemAssociation kind="gameobject" entry="1165" name="Gunther\'s Books"/></Objective>')
    q=node(obj,'Bring the Lich\'s Spellbook to Bethor Iceshard in the Undercity.')
    (tmp_path/'QuestObjectSpawns.realm.tsv').write_text('1165\t0\t2569.4\t-37.7\t33.3\n')
    db=NS(path=tmp_path/'CreatureSpawns.db')
    silverpine=NS(map_id=0,position=Vec3(500,1600,120))
    specs=compile_objectives(q,journal('item',"The Lich's Spellbook: 0/1"),db,silverpine)
    assert specs and specs[0].sources[0].entry==1165
