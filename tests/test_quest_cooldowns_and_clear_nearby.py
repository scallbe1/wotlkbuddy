"""Quests only cool down for a real reason; idle time clears nearby mobs."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing import clear_nearby as cn
from wotlkbuddy.questing.encounter import Enemy
from wotlkbuddy.questing.quest_batching import receiver_route_is_blocked
from wotlkbuddy.questing.quest_priority import ELITE_PATROL_COOLDOWN, remember_quest_deferral


def _state():
    return NS(player=NS(guid='g', level=17, dead=False, in_combat=False),
              quests=(NS(quest_id=424, complete=False, objectives=()),))


def test_low_mana_refusal_sets_no_cooldown():
    memory, logs = {}, []
    remember_quest_deferral(_state(), 424, memory,
        LiveControlError('Unsafe encounter: resource-gated corridor pack; recover and re-approach'),
        log=logs.append)
    assert memory == {} and 'no cooldown' in logs[0]


def test_elite_patrol_cooldown_is_three_minutes_not_ten(monkeypatch):
    from wotlkbuddy.questing import quest_priority
    from wotlkbuddy.questing.elite_evacuation import EliteEvacuation
    monkeypatch.setattr(quest_priority, 'quest_progress', lambda q: 0)
    monkeypatch.setattr(quest_priority, 'deferral_evidence', lambda s, e: ())
    import wotlkbuddy.questing.encounter_readiness as er
    monkeypatch.setattr(er, 'capability_signature', lambda s: ())
    memory = {}
    remember_quest_deferral(_state(), 424, memory, EliteEvacuation('elite patrol area evacuated'),
                            now=lambda: 0.)
    assert memory[('g', 424)][0] == ELITE_PATROL_COOLDOWN == 180.


def test_a_changed_pull_window_does_not_park_a_completed_quest():
    exc = LiveControlError('GameObject encounter unavailable; refreshing on next continuous cycle '
                           '(Unsafe encounter: independent pull window changed; reobserve)')
    assert not receiver_route_is_blocked(exc)


def _enemy(guid, name, level, x, cls='normal'):
    return Enemy(guid, 1, name, Vec3(x, 0, 0), level, cls, 200)


def _driver(enemies, factions=None):
    rows = [NS(guid=e.guid, faction=(factions or {}).get(e.guid, 7)) for e in enemies]
    return NS(awareness=NS(read=lambda s, p: rows,
                           survey=lambda s, w, probe=False: (s, tuple(enemies), ())))


def test_clear_candidates_takes_xp_worthy_normals_nearest_first():
    where = NS(position=Vec3(0, 0, 0), map_id=0)
    enemies = (_enemy('far', 'Worg', 14, 30), _enemy('near', 'Worg', 15, 10),
               _enemy('gray', 'Rat', 9, 5), _enemy('elite', 'Boss', 16, 8, 'elite'),
               _enemy('high', 'Ogre', 19, 6), _enemy('out', 'Worg', 15, 60))
    got = cn.clear_candidates(_state(), where, _driver(enemies))
    assert [e.guid for e, _ in got] == ['near', 'far']


def test_clear_nearby_pulls_and_counts_only_xp_kills(monkeypatch):
    import wotlkbuddy.questing.milestone_grind as mg
    import wotlkbuddy.questing.defense as defense
    where = NS(position=Vec3(0, 0, 0), map_id=0)
    driver = _driver((_enemy('a', 'Worg', 15, 10), _enemy('b', 'Bear', 15, 20)))
    xp = [100]
    def state():
        return NS(player=NS(guid='g', level=17, dead=False, in_combat=False),
                  player_xp=xp[0], player_xp_max=1000)
    pulled = []
    def pull(s, *, goal, **kw):
        pulled.append(goal.name)
        xp[0] += 50 if goal.name == 'Worg' else 0
        return state()
    monkeypatch.setattr(mg, 'grind_one_pull', pull)
    monkeypatch.setattr(defense, 'guard_defense', lambda s, **kw: None)
    logs = []
    kills = cn.clear_nearby(location=lambda: (state(), where), cap=state, driver=driver,
                            log=logs.append, max_pulls=3)
    assert kills == 1 and pulled == ['Worg', 'Bear']
    assert any('Clearing nearby while quests wait: Worg' in line for line in logs)


def test_a_potion_errand_never_crosses_a_recent_death_site():
    from wotlkbuddy.questing.death_hazards import DeathHazards, errand_crosses_death
    memory = DeathHazards()
    memory.record('g', 0, Vec3(11.6, 1324.5, 61.5), now=lambda: 0.)
    origin, wallace = Vec3(400, 1250, 70), Vec3(-755, 1497, 17)
    assert errand_crosses_death(memory, 'g', 0, origin, wallace, ) is not None
    # 27 minutes later the camp is still remembered for errands...
    assert memory.sites('g', 0, now=lambda: 27 * 60.)
    # ...but objectives keep their own, shorter, two-death rule.
    assert not memory.risky('g', 0, Vec3(11.6, 1324.5, 61.5), now=lambda: 27 * 60.)
    # A supplier the other way is fine.
    assert errand_crosses_death(memory, 'g', 0, origin, Vec3(549, 1603, 128)) is None


def test_far_from_the_recorded_silverpine_corridor_walk_to_its_start():
    # The Skittering Blood camp sits past the corridor's south end; from far
    # away the planner never joined it and gave up on the elite patrol.
    from wotlkbuddy.questing.recorded_corridors import corridor_entry, recorded_corridors
    name, points = recorded_corridors(0)[0]
    camp = Vec3(1221.1, 1887.7, 11.5)
    found = corridor_entry(0, Vec3(450, 1350, 90), camp)
    assert found is not None and found[0] == name
    # The camp is nearer the corridor's middle-south, so the walk starts at the
    # far (north) end and follows the recording toward the camp.
    assert found[1] in (points[0], points[-1])
    assert corridor_entry(0, points[5], camp) is None  # already joinable
    assert corridor_entry(0, Vec3(450, 1350, 90), Vec3(-755, 1497, 17)) is None


def test_held_vendor_roads_are_not_walked_below_their_level(tmp_path):
    from wotlkbuddy.questing import vendor_roads
    policy = tmp_path / 'roads.tsv'
    policy.write_text('3534\tWallace the Blind\t28\ttest\n')
    def open_only(options, **kw):
        return vendor_roads.open_only(options, path=policy, **kw)
    wallace = (NS(entry=3534), 'Wallace the Blind')
    edwin = (NS(entry=2140), 'Edwin Harly')
    logs = []
    assert open_only((wallace, edwin), level=17, log=logs.append) == [edwin]
    assert open_only((wallace,), level=17, log=logs.append) == []
    assert open_only((wallace,), level=28) == [wallace]


def test_hearth_never_binds_in_a_town_far_below_the_character():
    from wotlkbuddy.live.world_map_catalog import town_level
    from wotlkbuddy.questing.hearth import inn_too_low
    assert town_level("Gallows' End Tavern") == 8   # Brill's inn: Tirisfal's typical level
    assert town_level('The Sepulcher') == 10
    assert inn_too_low(5688, 17) == 8               # Innkeeper Renee, Brill
    assert inn_too_low(6739, 17) is None            # Innkeeper Bates, the Sepulcher
    assert inn_too_low(5688, 12) is None


def test_run_start_skips_the_trainer_when_this_level_is_covered(monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.questing import session_training as st
    goal = NS(level=16, pending=False, clean_audit_holds=lambda level: level in (16, 17))
    state = NS(player=NS(level=17, guid='g'), resources=NS(money_copper=1))
    monkeypatch.setattr(st, 'training_priority', lambda *a, **k: (state, goal, False))
    monkeypatch.setattr(st, 'missing_frost_requires_check', lambda *a: False)
    monkeypatch.setattr(st, 'rank_training_due', lambda *a: False)
    logs = []
    args = NS(only='train', _town_start=True)
    assert st.execute_training_phase(args, quest_profile=None, profiles_root=None, cap=None,
        driver=None, location=None, pid=1, nav=None, db=None, hud=None,
        set_native_status=None, serialize_vendor_sale=None, report={},
        log=logs.append) is None
    assert any('already trained' in line for line in logs)
