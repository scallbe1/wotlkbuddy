"""Quest coverage must not confuse an absent history flag with completion."""
from types import SimpleNamespace as NS
from wotlkbuddy.questing.profile import QuestingProfile, OrderStep, QuestSpec, ObjectiveSpec
from wotlkbuddy.questing.quest_audit import audit_profile_quests


def test_reconcile_observed_and_unknown_quest_status():
    steps=tuple(OrderStep('pickup',qid,f'Quest {qid}',100,npc_name='Quest giver',
                         conditions=('Me.Class == WoWClass.Warrior',) if qid==7 else ())
                for qid in range(1,9))
    profile=QuestingProfile('Native','profile.xml',(
        QuestSpec(2,'Active',(ObjectiveSpec('CollectItem',100,5,(),()),)),),
        (),steps,.2,2,())
    def q(qid,complete=False,objectives=()):
        return NS(quest_id=qid,title=f'Quest {qid}',complete=complete,objectives=objectives)
    state=NS(truncated=False,player=NS(guid='guid',name='Mage',level=11),
             resources=NS(race_token='Scourge',class_token='MAGE'),
             quests=(q(2,objectives=(NS(description='Pelt 3/5',done=False),
                                    NS(description='Thread 0/1',done=False))),
                     q(3,True),q(6),q(99)),
             quest_completions=((1,True),(4,False),(6,True)))
    audit=audit_profile_quests(profile,state)
    rows={r['quest_id']:r for r in audit['quests']}
    assert [rows[i]['status'] for i in range(1,9)]==[
        'completed','active','ready_to_turn_in','not_completed',
        'history_unknown','history_conflict','not_applicable','history_unknown']
    assert rows[2]['issues']==['objective count differs: 1 XML vs 2 live']
    assert audit['active_outside_profile'][0]['quest_id']==99
    assert rows[4]['pickups'][0]['entry']==100


def test_live_status_argument_registration_and_default_profile_root():
    import argparse
    from pathlib import Path
    from wotlkbuddy.cli import _register_live_status

    parser = argparse.ArgumentParser()
    _register_live_status(parser.add_subparsers(dest='command', required=True))
    args = parser.parse_args(['live-status', '--quest-audit', '--countdown', '0'])
    assert args.quest_audit
    from wotlkbuddy.questing.profile import bundled_questing_profiles
    assert Path(args.profiles_root) == bundled_questing_profiles()
    assert args.countdown == 0
    assert not parser.parse_args(['live-status']).quest_audit
    assert parser.parse_args(['live-status', '--profiles-root', 'custom']).profiles_root == 'custom'


def test_active_coverage_accounts_for_unselected_and_missing_quests():
    from wotlkbuddy.questing.objective_diagnostics import active_journal_coverage
    profile=NS(quests=[NS(quest_id=10,objectives=()),NS(quest_id=11,objectives=())],steps=[
        NS(quest_id=10,kind='objective',supported=True),
        NS(quest_id=11,kind='objective',supported=True),
        NS(quest_id=12,kind='pickup',supported=True),
        NS(quest_id=13,kind='turnin',supported=True)])
    state=NS(quests=[NS(quest_id=q,title=f'Quest {q}',complete=q in (13,14),
                        objectives=()) for q in (10,11,12,13,14,15)])
    rows=active_journal_coverage(profile,state,NS(quest_id=10))
    assert {r['quest_id']:r['status'] for r in rows}=={
        10:'selected',11:'pending',12:'missing_objective_steps',
        13:'ready_to_turn_in',14:'missing_turnin',15:'outside_profile'}


def test_cross_zone_audit_calls_out_unfinished_unknown_quest():
    from wotlkbuddy.questing.objective_diagnostics import report_active_journal
    from wotlkbuddy.game.types import Vec3
    profile=NS(quests=[NS(quest_id=20,objectives=[NS(hotspots=(Vec3(9000,0,0),))])],
               steps=[NS(quest_id=20,kind='objective',supported=True,world_position=None),
                      *[NS(quest_id=i,kind='pickup',supported=True,world_position=Vec3(0,0,0))
                        for i in (1,2,3)]])
    state=NS(quests=[NS(quest_id=20,title='Remote',complete=False,objectives=()),
                     NS(quest_id=99,title='Unmapped',complete=False,objectives=())])
    report={}
    messages=[]
    report_active_journal(profile,state,NS(quest_id=20),report,messages.append)
    assert len(report['active_journal_coverage'])==2
    assert any('Cross-zone objective' in m and '99 Unmapped' in m for m in messages)
