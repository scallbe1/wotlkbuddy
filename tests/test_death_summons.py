"""Creatures that appear only when another dies are hunted through their summoner."""
from wotlkbuddy.questing.death_summons import summoners_of, with_summoners


def test_nightlash_comes_when_a_rot_hide_mystic_dies():
    # The Dead Fields (437): Nightlash (1983) has no spawn; a dying Rot Hide
    # Mystic (1773) summons her at the Dead Fields (realm SmartAI, 20%).
    assert summoners_of(1983) == (1773,)
    assert with_summoners((1983,)) == (1983, 1773)


def test_ordinary_creatures_bring_nothing_extra():
    assert with_summoners((1780, 1781)) == (1780, 1781)
    assert summoners_of(None) == ()


def test_nightlash_is_a_summoned_source_and_out_of_range_targets_are_followed():
    # Live 20261213-204710: Tras saw Nightlash 49 yards away, walked 17 yards
    # toward her, found her out of range and went back to Rot Hide Mystics.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.death_summons import summoners_of
    from wotlkbuddy.questing.hunt_engagement import in_fireball_range
    assert summoners_of(1983) and not summoners_of(1773)
    target=lambda r:NS(combat_target=NS(entry_id=1983,attackable=True,dead=False,fireball_in_range=r))
    assert in_fireball_range(target(True),1983)
    assert not in_fireball_range(target(False),1983)


def test_the_range_check_takes_a_log_and_the_first_aid_gate_wraps_prepare_engagement():
    # Live 20261214-151106: in_fireball_range sat between @first_aid_gate and
    # prepare_engagement, so the gate wrapped the wrong function and the
    # three-argument call crashed the run.
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import hunt_engagement as he
    logs = []
    state = NS(combat_target=None)
    assert he.in_fireball_range(state, 1983, logs.append) is False and logs
    assert he.prepare_engagement.__wrapped__.__name__ == 'prepare_engagement'


def test_verog_is_hunted_where_his_kolkars_stand():
    """Live 20270101-202856: 'missing_definition' all day; he has no spawn, a dying Kolkar calls him (3 in 100)."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import quest_ways
    camp, far = Vec3(-1250, -2700, 95), Vec3(-1000, -2200, 95)
    db = NS(find=lambda entry, map_id, limit: [NS(position=p) for p in (camp, far)] if entry == 3275 else [])
    quest = NS(quest_id=851, objectives=(NS(index=1, done=False, kind='item', description="Verog's Head: 0/1"),))
    (spec,) = quest_ways.plan(quest, db, NS(map_id=1, position=Vec3(-2027, -3258, 92)))
    assert spec.hotspots == (camp,) and [s.entry for s in spec.sources] == [3395]


def test_those_by_his_tent_first_and_how_many_he_has_killed():
    """The operator 20270101: 'He keeps saying collected verog's head 0 of 1 and 3395 only comes when another dies'."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.combat.mob_roles import realm_names
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.live.plain_log import PlainLog
    from wotlkbuddy.questing import death_summons as ds
    assert ds.out_of_sight((3395, 3274, 3275, 3397), Vec3(-1210, -2100, 95))
    assert not ds.out_of_sight((3395, 3274, 3275, 3397), Vec3(-1210, -2400, 95)), 'he hears it from there'
    assert ds.out_of_sight((1983, 1773), Vec3(1073, 1400, 28)), 'nobody cries out for Nightlash'
    assert not ds.out_of_sight((3395, 3274, 3275, 3397), Vec3(-1250, -2700, 95))
    assert not ds.out_of_sight((3275,), Vec3(-1210, -2400, 95))                     # a hunt for the Kolkars themselves
    plain, said = PlainLog(now=lambda: 0.), []
    say = lambda line: said.append(plain.line(line))
    kill = lambda n: (n, f'0xF130000CCB00000{n}', 'Kolkar Marauder')                # 0xCCB = 3275
    me = NS(player=NS(guid='test'), recent_kills=(kill(1),))
    ds.tell(me, [3395], realm_names(), say)
    me.recent_kills = (kill(1), kill(2))
    ds.tell(me, [3395], realm_names(), say)
    ds.tell(me, [3395], realm_names(), say)
    assert [s for s in said if s] == [
        'Verog the Dervish comes when one of these dies, about 3 times in 100: Kolkar Pack Runner, Kolkar Marauder, Kolkar Bloodcharger',
        'Killed 1 so far for Verog the Dervish, who has not come yet', 'Killed 2 so far for Verog the Dervish, who has not come yet']
    assert plain.line("CollectItem 5023 (Verog's Head) inventory=0, journal=0/1") is None


KOLKAR = (3395, 3274, 3275, 3397)


def hunted(monkeypatch, where, **args):
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing.hunt_search import search_spawn_candidates
    from wotlkbuddy.questing.worlddata import Spawn
    north, south = Spawn(3275, 1, -1237.8, -2084.8, 91.5), Spawn(3274, 1, -1154.1, -2780.1, 91.7)
    near = lambda db, entry, origin, radius, **k: [s for s in (north, south) if s.entry == entry
                                                   and s.position.distance_to(origin) <= radius]
    far = lambda db, entry, hotspots, **k: [s for s in (north, south) if s.entry == entry and s.position in hotspots]
    return search_spawn_candidates(
        spawns=None, world=NS(map_id=1, position=where), spec=NS(hotspots=(south.position,)), allowed_sources=KOLKAR,
        expected=3395, refresh_rounds=0, unhittable_positions=(), failed_navigation={}, reference_search_points=(),
        collect_items=True, nearest_objective_spawns=near, distant_objective_spawns=far, log=lambda _: None, **args)


def test_on_his_way_to_the_tent_he_does_not_stay_with_kolkars_far_from_it(monkeypatch):
    # Live 20270102-005344, the operator: 'it feels like we are killing things far away from where he will appear'.
    from wotlkbuddy.game.types import Vec3
    found = hunted(monkeypatch, Vec3(-1200, -2100, 92))
    assert found.remote_camp and [s.entry for s in found.candidates] == [3274]


def test_when_a_dying_kolkar_cries_for_verog_he_runs_to_the_tent(monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import death_summons as ds
    monkeypatch.setattr(ds, '_CALLED', {})
    monkeypatch.setattr(ds, '_GONE', {})
    clock, said = [1000.], []
    now = lambda: clock[0]
    monkeypatch.setattr(ds.waiting, '__defaults__', (now,))
    marauder, verog = NS(entry=3275), NS(entry=3395)
    here, tent = NS(position=Vec3(-1150, -2950, 92)), NS(position=Vec3(-1209, -2739, 103))
    look = lambda rows, where, *yells: ds.look_for(NS(yells=yells), KOLKAR, rows, where, said.append, now)
    assert look([marauder], here) == ([marauder], False)
    assert look([marauder], here, (40, 'Gazrog', 'Work, you dogs!')) == ([marauder], False)
    cry = (3, 'Kolkar Marauder', 'I am slain!  Summon Verog!')
    assert look([marauder], here, cry) == ([], True) and said == ['Verog the Dervish has come; going to him, 233 yards away']
    (goal,) = hunted(monkeypatch, here.position).candidates
    assert goal.entry == 3395 and goal.position.distance_to(tent.position) < 15
    assert look([marauder, verog], tent, cry) == ([verog], True)
    clock[0] += 60
    later = (63, *cry[1:])
    assert look([marauder], tent, later) == ([marauder], False) and 'not here any more' in said[-1]
    assert look([marauder], here, later) == ([marauder], False), 'the same cry does not send him back'
    clock[0] += 100
    assert look([marauder], here, (163, *cry[1:]), (1, *cry[1:]))[1], 'another one does'
    clock[0] += 301
    assert ds.waiting(KOLKAR) is None


def test_the_addon_tells_what_was_cried_out():
    from wotlkbuddy.live.yells import with_yells
    from dataclasses import dataclass

    @dataclass
    class State:
        yells: tuple = ()
    seen = []
    decode = with_yells(lambda data, sequence: seen.append(data) or State())
    assert decode(b'V\t1\nMY\t3\tKolkar Marauder\tI am slain!  Summon Verog!\nMY\tx\ty\nEND', 1).yells == (
        (3, 'Kolkar Marauder', 'I am slain!  Summon Verog!'),)
    assert seen == [b'V\t1\nEND'] and decode(b'V\t1', 2).yells == ()


def test_a_quest_that_takes_a_lucky_kill_holds_nothing_up(monkeypatch):
    """The operator 20270101: 'is this quest even worth doing? sounds like we could be there a long time'."""
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import death_summons as ds
    from wotlkbuddy.questing.quest_priority import WHEN_NOTHING_ELSE, active_deferrals, rank_with_deferrals
    from wotlkbuddy.questing.session_objectives import wait_for_deferred_objective
    monkeypatch.setattr(ds, '_CALLED', {})
    row = lambda text: (NS(index=1, done=False, kind='item', description=text),)
    verog = NS(quest_id=851, title='Verog the Dervish', complete=False, objectives=row("Verog's Head: 0/1"))
    nightlash = NS(quest_id=437, title='The Dead Fields', complete=False, objectives=row('Essence of Nightlash: 0/1'))
    eggs = NS(quest_id=868, title='Egg Hunt', complete=False, objectives=row('Silithid Egg: 0/12'))
    assert ds.by_luck(verog) and not ds.by_luck(nightlash) and not ds.by_luck(eggs)
    me = NS(player=NS(guid='me', level=21), quests=(verog, eggs))
    assert active_deferrals(me, {}) == {851: WHEN_NOTHING_ELSE}
    rank = rank_with_deferrals(lambda q: (0, q.quest_id), me, {})
    assert min((verog, eggs), key=rank) is eggs
    args = NS(_session_identity='x', _quest_deferrals={})
    assert not wait_for_deferred_objective(args, me, verog, {}, lambda _: None), 'with nothing else he does it'
    ds._CALLED[3395] = ds.monotonic()-10
    assert not ds.by_luck(verog) and active_deferrals(me, {}) == {}, 'he stands at his tent now'
