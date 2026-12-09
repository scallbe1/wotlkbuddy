from types import SimpleNamespace as NS
import pytest

from wotlkbuddy.questing.quest_metadata import metadata_for, catalog_giver_matches, nearby_offer_eligible
from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog


def fixture(tmp_path,*,count=3):
    path=tmp_path/'QuestCatalog.realm.xml'
    rows=[]
    for qid,previous,giver in ((100,0,77),(101,100,88),(102,101,88)):
        rows.append(f'<Quest id="{qid}" title="Test" minLevel="5" level="6" maxLevel="0" '
                    f'raceMask="690" classMask="0" questType="2" disabled="false">'
                    f'<Requirements PrevQuestID="{previous}" ExclusiveGroup="0" NextQuestID="0"/>'
                    f'<Giver kind="creature" entry="{giver}" name="Test NPC"/>'
                    '<Objectives><Objective type="collect_item" entry="555" count="1"/></Objectives></Quest>')
    path.write_text(f'<QuestCatalog schemaVersion="1" questCount="{count}">'+
                    ''.join(rows)+'</QuestCatalog>',encoding='utf-8')
    return path


def test_xml_overrides_tsv_and_blocks_unrewarded_prerequisite(tmp_path):
    path=fixture(tmp_path)
    catalog=metadata_for(NS(path=tmp_path/'CreatureSpawns.db'))
    assert catalog is load_realm_catalog(path)
    state=NS(player=NS(level=6),resources=NS(race_token='Scourge',class_token='MAGE'),
             quest_completions=())
    rule=catalog[101]
    def eligible(active,done):
        return nearby_offer_eligible(rule,state,metadata=catalog,active=active,done=done)
    assert not eligible(set(),set())
    assert not eligible({100},set())
    assert eligible(set(),{100})
    assert not eligible({101},{100})
    assert not eligible(set(),{100,101})
    state.player.level=4
    assert not eligible(set(),{100})
    assert catalog_giver_matches(catalog,NS(quest_id=101,entry=88))
    assert not catalog_giver_matches(catalog,NS(quest_id=101,entry=77))
    assert not catalog_giver_matches(catalog,NS(quest_id=999,entry=88))
    assert catalog.records[101].find('Objectives/Objective').get('entry')=='555'


def test_incomplete_catalog_is_rejected(tmp_path):
    with pytest.raises(ValueError,match='count mismatch'):
        load_realm_catalog(fixture(tmp_path,count=4))
