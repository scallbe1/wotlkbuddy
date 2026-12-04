from types import SimpleNamespace as NS
from wotlkbuddy.horde.trainer_eligibility import eligible_trainers,remember_empty_trainer


def test_starter_trainer_has_no_new_rank_at_level_14(tmp_path):
    db=NS(path=tmp_path/'CreatureSpawns.db')
    (tmp_path/'MageTrainerSpells.local.tsv').write_text(
        'entry\tspell\trequired_level\n2124\t1\t6\n100\t2\t14\n')
    state=NS(player=NS(guid='owner',level=14))
    trainers=(NS(entry=2124),NS(entry=100))
    goal=NS(level=12,pending=())
    assert eligible_trainers(trainers,db,state,goal,NS())==(trainers[1],)


def test_empty_trainer_is_not_a_completed_character_audit():
    state=NS(player=NS(guid='owner',level=14))
    driver=NS()
    trainer=NS(entry=2124)
    remember_empty_trainer(driver,state,trainer)
    assert not eligible_trainers((trainer,),NS(),state,None,driver)
    state.player.level=16
    assert eligible_trainers((trainer,),NS(),state,None,driver)==(trainer,)


def test_old_fire_blast_rank_selects_trainer_that_actually_offers_upgrade(tmp_path):
    db=NS(path=tmp_path/'CreatureSpawns.db')
    (tmp_path/'MageTrainerSpells.local.tsv').write_text(
        'entry\tspell\trequired_level\n2124\t2136\t6\n100\t2137\t14\n')
    state=NS(player=NS(guid='owner',level=14),
             action_spells=(NS(name='Fire Blast',spell_id=2136),))
    trainers=(NS(entry=2124),NS(entry=100))
    assert eligible_trainers(trainers,db,state,NS(level=14,pending=()),NS())==(trainers[1],)
