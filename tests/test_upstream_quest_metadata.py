from types import SimpleNamespace as NS

from wotlkbuddy.horde.quest_metadata import (
    QuestCatalog, QuestMetadata, metadata_for, quest_eligible,
)


def state(level=12, race='Scourge', cls='MAGE'):
    return NS(player=NS(level=level),
              resources=NS(race_token=race, class_token=cls))


def rule(qid,previous=0,next_quest=0,group=0,*,minimum=1,level=5,
         races=0,classes=0):
    return QuestMetadata(qid,minimum,level,0,races,classes,previous,group,2,
                         next_quest)


def test_bundled_reference_covers_all_upstream_quests(tmp_path):
    db=NS(path=tmp_path/'CreatureSpawns.db')
    catalog=metadata_for(db)
    assert len(catalog)==9464
    calvin=catalog[590]
    assert (calvin.level,calvin.minimum,calvin.previous)==(5,1,8)
    assert metadata_for(db) is catalog


def test_stale_chain_link_never_starves_a_live_offer():
    # 'A Rogue's Deal' is quest 590 on this realm; upstream marks it after
    # legacy quest 8, an independent duplicate the realm offers alongside it.
    # The old previous-link gate starved 590 forever while Calvin Montague
    # stood in Brill with the quest available.
    calvin=rule(590,previous=8,minimum=1,level=5,races=690)
    rows=QuestCatalog({590:calvin})
    assert rows.eligible(calvin,state(),set(),set())
    assert rows.eligible(calvin,state(),set(),{8})


def test_realm_enforced_gates_still_apply():
    rows=QuestCatalog({
        1:rule(1,minimum=20),          # MinLevel beyond the character
        2:rule(2,level=40),            # QuestLevel beyond the character
        3:rule(3,races=1),             # AllowableRaces excludes Scourge
        4:rule(4,minimum=1,level=1),
    })
    assert not rows.eligible(rows[1],state(),set(),set())
    assert not rows.eligible(rows[2],state(),set(),set())
    assert not rows.eligible(rows[3],state(),set(),set())
    assert rows.eligible(rows[4],state(),set(),set())


def test_class_mask_is_advisory_because_the_realm_has_no_class_gate():
    # This realm's quest_template has no class column; class quests are
    # separate quest IDs gated by profile <If> conditions.  A static warrior
    # mask must not block a mage from a quest the NPC actually offers.
    warrior_only=rule(1818,classes=1)
    rows=QuestCatalog({1818:warrior_only})
    assert rows.eligible(warrior_only,state(cls='MAGE'),set(),set())


def test_chain_and_group_metadata_still_parses_and_drives_order_helpers():
    rows=QuestCatalog({1:rule(1,next_quest=3),2:rule(2),3:rule(3,previous=2)})
    # Ordering helpers keep their data even though eligibility no longer
    # enforces it: earlier-same-giver logic reads next_quest links.
    assert rows.previous_links[3] and rows[3].next_quest==0
    assert rows[1].next_quest==3


def test_custom_export_takes_precedence_and_legacy_format_still_works(tmp_path):
    db=NS(path=tmp_path/'CreatureSpawns.db')
    path=tmp_path/'QuestMetadata.local.tsv'
    path.write_text('590\t1\t9\t0\t0\t0\t0\t0\t2\n',encoding='utf8')
    catalog=metadata_for(db)
    assert len(catalog)==1
    assert catalog[590].level==9 and catalog[590].next_quest==0


def test_local_realm_catalog_defers_active_predecessor_and_wrong_class(tmp_path):
    from wotlkbuddy.horde.quest_metadata import nearby_offer_eligible
    db=NS(path=tmp_path/'CreatureSpawns.db')
    (tmp_path/'QuestMetadata.local.tsv').write_text(
        '101\t1\t5\t0\t0\t0\t100\t0\t2\t0\n'
        '102\t1\t5\t0\t0\t1\t0\t0\t2\t0\n')
    catalog=metadata_for(db)
    def eligible(qid,active=(),done=(),cls='MAGE'):
        return nearby_offer_eligible(catalog[qid],state(cls=cls),metadata=catalog,
                                     active=active,done=done)
    assert catalog.authoritative
    assert not eligible(101,{100})
    assert eligible(101,done={100})
    assert eligible(101)  # Missing history is not proof of a prerequisite failure.
    assert not eligible(102)
    assert eligible(102,cls='WARRIOR')
    assert eligible(102,cls='')  # Unknown class is not a verified mismatch.
