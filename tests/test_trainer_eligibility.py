from types import SimpleNamespace as NS
from wotlkbuddy.questing.trainer_eligibility import eligible_trainers,remember_empty_trainer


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


def test_essential_training_can_take_long_verified_route():
    from wotlkbuddy.questing.trainer_eligibility import training_route_acceptable
    class Point:
        def __init__(self,x):
            self.x=x
        def distance_to(self,other):
            return abs(self.x-other.x)
    origin,destination=Point(0),Point(900)
    path=[origin,Point(450),destination]
    assert not training_route_acceptable(path,origin,destination)
    assert training_route_acceptable(path,origin,destination,essential=True)
    assert not training_route_acceptable([],origin,destination,essential=True)
    assert not training_route_acceptable(path[:-1],origin,destination,essential=True)
    assert not training_route_acceptable(path[1:],origin,destination,essential=True)


def test_a_nearby_trainer_with_nothing_to_teach_does_not_hide_a_far_one(tmp_path):
    """Live: owed level 18 spells were skipped because the first radius held
    a trainer with nothing to teach, so Cain Firesong (2100 y) was never seen."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing.service_travel import LOCAL_RADIUS, TRAINER_RADIUS
    from wotlkbuddy.questing.trainer_eligibility import widening_trainers
    db=NS(path=tmp_path/'CreatureSpawns.db')
    (tmp_path/'MageTrainerSpells.local.tsv').write_text(
        'entry\tspell\trequired_level\n2124\t1\t6\n2128\t3140\t18\n')
    near,far=NS(entry=2124,name='Isabella'),NS(entry=2128,name='Cain Firesong')
    def catalog(*,radius,**_):
        return (near,) if radius<=LOCAL_RADIUS else (near,far) if radius>=TRAINER_RADIUS else (near,)
    found,candidates=widening_trainers(profile=None,db=db,where=NS(position=Vec3(0,0,0),map_id=0),
        profiles_root=None,catalog=catalog,state=NS(player=NS(guid='me',level=18,quests=())),
        goal=NS(level=17,pending=()),driver=NS())
    assert candidates==(far,)


def test_owed_training_does_not_wait_on_a_single_long_mesh_query(monkeypatch):
    from wotlkbuddy.game.types import Vec3
    import wotlkbuddy.questing.trainer_eligibility as te
    cain=NS(entry=2128,name='Cain Firesong',position=Vec3(2257,233,0))
    monkeypatch.setattr(te,'widening_trainers',lambda **k:((cain,),(cain,)))
    nav=NS(find_path=lambda m,a,b:[a,Vec3(900,900,0)])  # partial path
    where=NS(position=Vec3(511,1504,0),map_id=0)
    logs=[]
    got=te.automatic_training_candidate(NS(),None,None,lambda:(NS(player=NS(level=18)),where),None,nav,
        NS(),NS(level=17,pending=()),logs.append,essential=True)
    assert got is cain and any('Essential training' in m for m in logs)
