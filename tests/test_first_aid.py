"""First aid learn-phase memory, selection and failure containment."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import first_aid
from wotlkbuddy.live.control import LiveControlError


def _scene(level=8):
    return (NS(player=NS(level=level, guid='GUID-1', name='Aarr')),
            NS(position=Vec3(2200.0, 200.0, 30.0), map_id=0))


class Spawns:
    def __init__(self, points):
        self.points = points

    def find(self, entry, map_id, limit):
        return [NS(position=p) for p in self.points.get(entry, [])]


def _phase(monkeypatch, tmp_path, logs=None, db=None, cap_state=None,
           offer=('First Aid',), level=8):
    visits = []
    purchases = []
    def fake_visit(**kw):
        visits.append(kw)
        service = kw.get('service')
        if service is not None:
            service(None)
    monkeypatch.setattr(first_aid, 'visit_service_npc', fake_visit)
    monkeypatch.setattr(first_aid, 'train_available_mage_spells',
                        lambda **kw: purchases.append(kw) or tuple(offer))
    report = {}
    first_aid.first_aid_phase(
        object(), cap=lambda: _scene(level)[0], driver=object(),
        location=lambda: _scene(level), pid=1, nav=object(),
        db=db if db is not None else Spawns({5759: [Vec3(2246.0, 240.0, 34.0)]}),
        hud=NS(set=lambda **kw: None), set_native_status=lambda kind: None,
        report=report, log=(logs if logs is not None else []).append,
        memory_root=tmp_path)
    return visits, purchases, report


def test_memory_roundtrip(tmp_path):
    first_aid.save_memory('g', 'Aarr',
                          first_aid.FirstAidMemory(True, 123.0), tmp_path)
    memory = first_aid.load_memory('g', 'Aarr', tmp_path)
    assert memory is not None and memory.known and memory.last_visit == 123.0
    assert first_aid.load_memory('other', 'Aarr', tmp_path) is None


def test_service_filter_matches_first_aid_only():
    assert first_aid.first_aid_service('First Aid', '')
    assert first_aid.first_aid_service('First Aid', 'Apprentice')
    assert first_aid.first_aid_service('Linen Bandage', '')
    # A class trainer lists the skill as 'Apprentice First Aid' (empty rank);
    # that was the exact label missed on the live Neela visit.
    assert first_aid.first_aid_service('Apprentice First Aid', '')
    # Run 8 (20261129-073233): the frame showed Anti-Venom and Wool Bandage
    # as available and the narrow filter bought neither. Every 3.3.5 recipe
    # is now in scope; the frame's own available flag gates the purchase.
    assert first_aid.first_aid_service('Heavy Linen Bandage', '')
    assert first_aid.first_aid_service('Anti-Venom ', '')
    assert first_aid.first_aid_service('Wool Bandage', '')
    assert not first_aid.first_aid_service('Frostbolt', 'Rank 2')


def test_trainer_selected_only_within_radius():
    near = Vec3(2246.0, 240.0, 34.0)
    far = Vec3(9000.0, 9000.0, 34.0)
    origin = Vec3(2200.0, 200.0, 30.0)
    picked = first_aid.first_aid_trainer(spawns=Spawns({5759: [far, near]}),
                                         map_id=0, origin=origin)
    assert picked is not None and picked.name == 'Nurse Neela'
    assert picked.position == near
    assert first_aid.first_aid_trainer(spawns=Spawns({5759: [far]}),
                                       map_id=0, origin=origin) is None


def test_phase_learns_once_and_persists(monkeypatch, tmp_path):
    logs = []
    visits, purchases, report = _phase(monkeypatch, tmp_path, logs)
    assert len(visits) == 1 and len(purchases) == 1
    assert purchases[0]['name_filter'] is first_aid.first_aid_service
    assert report['first_aid_services'] == ['First Aid']
    assert any('First Aid skill purchased' in line for line in logs)
    memory = first_aid.load_memory('GUID-1', 'Aarr', tmp_path)
    assert memory is not None and memory.known and memory.level == 8


def test_phase_skips_when_known(monkeypatch, tmp_path):
    first_aid.save_memory('GUID-1', 'Aarr',
                          first_aid.FirstAidMemory(True, 0.0, 8), tmp_path)
    visits, purchases, _ = _phase(monkeypatch, tmp_path)
    assert not visits and not purchases


def test_trainer_selling_apprentice_first_aid_marks_skill(monkeypatch, tmp_path):
    # The realm sells the skill as 'Apprentice First Aid' (creature_template
    # name); the old startswith('first aid') check missed it and re-walked
    # the trainer on every start despite a successful purchase.
    logs = []
    _phase(monkeypatch, tmp_path, logs, offer=('Apprentice First Aid',))
    assert any('First Aid skill purchased' in line for line in logs)
    memory = first_aid.load_memory('GUID-1', 'Aarr', tmp_path)
    assert memory is not None and memory.known


def test_empty_completed_visit_is_an_audit_not_a_retry(monkeypatch, tmp_path):
    # Run 20261129-172314: the walk bought nothing ('no observed level-
    # eligible spells'), known stayed False and the next start re-walked
    # Neela for the same empty frame. A completed visit is proof for now.
    logs = []
    visits, _, _ = _phase(monkeypatch, tmp_path, logs, offer=())
    assert len(visits) == 1
    assert any('nothing learnable' in line for line in logs)
    memory = first_aid.load_memory('GUID-1', 'Aarr', tmp_path)
    assert memory is not None and memory.known and memory.level == 8
    # Same level, same start: no second walk.
    again, _, _ = _phase(monkeypatch, tmp_path)
    assert not again


def test_known_audit_rechecks_after_four_levels(monkeypatch, tmp_path):
    first_aid.save_memory('GUID-1', 'Aarr',
                          first_aid.FirstAidMemory(True, 0.0, 13), tmp_path)
    visits, _, _ = _phase(monkeypatch, tmp_path, level=16)
    assert not visits          # three levels: audit still stands
    visits, _, _ = _phase(monkeypatch, tmp_path, level=17)
    assert len(visits) == 1    # four levels: re-audit, skill may have grown


def test_phase_skips_below_level_five(monkeypatch, tmp_path):
    def scene():
        state, current = _scene()
        return NS(player=NS(level=4, guid='GUID-1', name='Aarr')), current
    monkeypatch.setattr(first_aid, 'visit_service_npc',
                        lambda **kw: (_ for _ in ()).throw(AssertionError))
    first_aid.first_aid_phase(
        object(), cap=lambda: scene()[0], driver=object(), location=scene,
        pid=1, nav=object(), db=Spawns({5759: [Vec3(2246.0, 240.0, 34.0)]}),
        hud=NS(set=lambda **kw: None), set_native_status=lambda kind: None,
        report={}, log=lambda message: None, memory_root=tmp_path)


def test_phase_defers_failures_without_raising(monkeypatch, tmp_path):
    def boom(**kw):
        raise LiveControlError('Safe living player required before service travel')
    monkeypatch.setattr(first_aid, 'visit_service_npc', boom)
    logs = []
    first_aid.first_aid_phase(
        object(), cap=lambda: _scene()[0], driver=object(), location=_scene,
        pid=1, nav=object(), db=Spawns({5759: [Vec3(2246.0, 240.0, 34.0)]}),
        hud=NS(set=lambda **kw: None), set_native_status=lambda kind: None,
        report={}, log=logs.append, memory_root=tmp_path)
    assert any('First Aid visit deferred' in line for line in logs)


def _craft_state(cloth, bandage=0, free=6):
    return NS(mage_supplies=NS(cloth_count=cloth, bandage_quantity=bandage),
              resources=NS(free_bag_slots=free))


class Driver:
    def __init__(self):
        self.chat_log = []

    def chat(self, line):
        self.chat_log.append(line)


def test_unobserved_legacy_recipes_are_not_cast():
    driver = Driver()
    state = _craft_state(6)
    assert first_aid.craft_all_cloth(state, driver=driver,
        log=lambda _: None, fresh=lambda *_: state) is state
    assert driver.chat_log == []


def _bandage_state(health, max_health=200, bandages=3, free=6):
    state = _craft_state(0, bandages, free)
    state.player = NS(health=health, max_health=max_health)
    state.mage_supplies.bandage_bag = 0
    state.mage_supplies.bandage_slot = 5
    state.mage_supplies.bandage_item_id = 1251
    return state


def test_bandage_used_below_threshold_and_confirmed():
    driver = Driver()
    logs = []
    after_state = _bandage_state(120)
    after_state.mage_supplies.bandage_quantity = 2
    final = first_aid.bandage_if_hurt(
        _bandage_state(50), driver=driver, log=logs.append,
        fresh=lambda previous, delay=.6: after_state)
    assert driver.chat_log == ['/use 0 5']
    assert final is after_state
    assert any('bandage applied' in line for line in logs)


def test_bandage_idle_when_healthy_or_out_of_stock():
    driver = Driver()
    for state in (_bandage_state(150), _bandage_state(40, bandages=0)):
        first_aid.bandage_if_hurt(state, driver=driver,
                                  log=lambda message: None,
                                  fresh=lambda previous, delay=.6: previous)
    assert driver.chat_log == []


def test_bandage_stops_after_unverified_use():
    driver = Driver()
    logs = []
    stuck = _bandage_state(40)
    first_aid.bandage_if_hurt(stuck, driver=driver, log=logs.append,
                              fresh=lambda previous, delay=.6: stuck)
    assert driver.chat_log == ['/use 0 5']
    assert any('no verified count change' in line for line in logs)


def test_continuous_first_aid_defers_remote_trainer(monkeypatch, tmp_path):
    logs, report = [], {}
    monkeypatch.setattr(first_aid, 'visit_service_npc',
                        lambda **kw: (_ for _ in ()).throw(AssertionError('remote detour')))
    first_aid.first_aid_phase(
        NS(_hunt_memory={}), cap=lambda: _scene()[0], driver=object(),
        location=_scene, pid=1, nav=object(),
        db=Spawns({5759: [Vec3(3200., 200., 30.)]}),
        hud=NS(set=lambda **kw: None), set_native_status=lambda kind: None,
        report=report, log=logs.append, memory_root=tmp_path)
    assert report['first_aid_deferred']['distance_yards'] == 1000
    assert 'deferred until nearby quest travel reaches town' in logs[-1]
    assert first_aid.load_memory('GUID-1', 'Aarr', tmp_path) is None


def _tier_supply(rank, cloth=0, stock=0, skill=25, cap=75):
    fabrics = [0]*7
    counts = [0]*14
    fabrics[(rank-1)//2] = cloth
    counts[rank-1] = stock
    return NS(bandage_rank=rank, cloth_totals=tuple(fabrics),
              bandage_totals=tuple(counts), first_aid_skill=skill, first_aid_cap=cap)


def test_first_aid_reserve_and_fabric_transition():
    def sale(item, qty, rank, stock):
        return first_aid.first_aid_sale_allowed(
            NS(item_id=item, quantity=qty), _tier_supply(rank, stock=stock))
    assert sale(2589, 20, 1, 40)  # 40 bandages: spare linen is sold
    assert sale(2589, 20, 2, 40)  # 40 Heavy Linen: spare linen is sold
    no_wool = NS(bandage_rank=3, cloth_totals=(20, 0, 0, 0, 0, 0, 0), bandage_totals=(0,)*14,
                 first_aid_skill=90, first_aid_cap=150)
    assert not first_aid.first_aid_sale_allowed(NS(item_id=2589, quantity=20), no_wool)  # linen still makes the stack
    assert sale(2592, 20, 3, 40)     # 40 wool bandages: spare wool cloth is sold
    assert not sale(4306, 20, 3, 40)
    assert not sale(3530, 20, 3, 39)
    assert sale(3530, 20, 3, 40)
    def old_stack(item, qty, rank, better):
        counts = [0]*14
        counts[rank-1] = better
        counts[first_aid.BANDAGE_IDS.index(item)] += qty
        return first_aid.first_aid_sale_allowed(NS(item_id=item, quantity=qty), NS(
            bandage_rank=rank, cloth_totals=(0,)*7, bandage_totals=tuple(counts)))
    assert not old_stack(1251, 20, 3, 19)  # only 19 Wool Bandages: keep the linen ones
    assert not old_stack(2581, 4, 3, 0)    # live: Wool learned, no wool cloth, 4 Heavy Linen sold
    assert not old_stack(2581, 1, 2, 19)   # 20 held: never trims the best stack below 20
    assert old_stack(2581, 1, 2, 20)       # 21 held: one spare
    assert old_stack(1251, 20, 3, 20)      # a full stack of Wool Bandages replaces them
    assert not sale(3531, 20, 3, 20)
    assert first_aid.first_aid_sale_allowed(NS(item_id=2589,quantity=20), None) is False
    assert first_aid.first_aid_sale_allowed(NS(item_id=777,quantity=1), None) is None


def _native_state(cloth, stock, skill, opened, rank=4):
    supply = _tier_supply(rank, cloth, stock, skill, 150)
    supply.first_aid_open = opened
    return NS(player=NS(guid='test', dead=False, in_combat=False),
              truncated=False, mage_supplies=supply, resources=NS(free_bag_slots=4))


def _native_driver():
    driver = Driver()
    driver.wow_is_foreground = lambda: True
    driver.emergency_stop_requested = lambda: False
    return driver


def test_known_recipe_crafting_verifies_both_inventory_deltas():
    driver = _native_driver()
    states = iter([_native_state(4, 10, 81, True),
                   _native_state(2, 11, 82, True),
                   _native_state(0, 12, 83, True),
                   _native_state(0, 12, 83, False)])
    final = first_aid.craft_all_cloth(_native_state(4, 10, 81, False),
        driver=driver, fresh=lambda *_: next(states), log=lambda _: None)
    assert driver.chat_log == ['/wbtcraft open', '/wbtcraft 4', '/wbtcraft 4', '/wbtcraft close']
    assert final.mage_supplies.bandage_totals[3] == 12
    assert final.mage_supplies.first_aid_open is False


def test_native_crafting_requires_verified_window_and_recipe():
    driver = _native_driver()
    state = _native_state(4, 10, 81, False)
    first_aid.craft_all_cloth(state, driver=driver, fresh=lambda *_: state,
                             log=lambda _: None)
    assert driver.chat_log == ['/wbtcraft open', '/wbtcraft close']


def test_native_crafting_stops_on_missing_inventory_delta():
    driver = _native_driver()
    opened = _native_state(4, 10, 81, True)
    closed = _native_state(4, 10, 81, False)
    states = iter([opened, opened, closed])
    first_aid.craft_all_cloth(closed, driver=driver, fresh=lambda *_: next(states),
                             log=lambda _: None)
    assert driver.chat_log == ['/wbtcraft open', '/wbtcraft 4', '/wbtcraft close']


def test_extended_first_aid_supplies_row():
    from wotlkbuddy.live.codec import _parse_mage_supplies
    row = ['X','1','1', '0','0','-1','0','0','-1','0','0',
           '-1','0','0','0','0','5','1251','20','23',
           '1','25','75', '23','0','0','0','0','0','0',
           '20',*(['0']*13),'1']
    parsed = _parse_mage_supplies(row, None)
    assert parsed.first_aid_open is True
    assert parsed.bandage_rank == 1
    assert parsed.first_aid_skill == 25 and parsed.first_aid_cap == 75
    assert parsed.cloth_totals[0] == 23
    assert parsed.bandage_totals[0] == 20


def test_legacy_boolean_audit_migrates_without_revisiting_trainer(monkeypatch,tmp_path):
    first_aid.save_memory('GUID-1','Aarr',
        first_aid.FirstAidMemory(True,0.,12,1),tmp_path)
    state,where=_scene(12)
    state.mage_supplies=NS(first_aid_skill=73)
    monkeypatch.setattr(first_aid,'visit_service_npc',
        lambda **_: (_ for _ in ()).throw(AssertionError('unnecessary trainer visit')))
    first_aid.first_aid_phase(NS(),cap=lambda:state,driver=object(),
        location=lambda:(state,where),pid=1,nav=object(),
        db=Spawns({5759:[where.position]}),hud=NS(set=lambda **_:None),
        set_native_status=lambda _:None,report={},log=lambda _:None,
        memory_root=tmp_path)
    memory=first_aid.load_memory('GUID-1','Aarr',tmp_path)
    assert memory.skill==73 and memory.skill_observed


def test_completed_audit_persists_numeric_skill_not_purchase_boolean(monkeypatch,tmp_path):
    state,where=_scene(12)
    state.mage_supplies=NS(first_aid_skill=73)
    monkeypatch.setattr(first_aid,'visit_service_npc',lambda **kw:kw['service'](None))
    monkeypatch.setattr(first_aid,'train_available_mage_spells',lambda **_:())
    first_aid.first_aid_phase(NS(),cap=lambda:state,driver=object(),
        location=lambda:(state,where),pid=1,nav=object(),
        db=Spawns({5759:[where.position]}),hud=NS(set=lambda **_:None),
        set_native_status=lambda _:None,report={},log=lambda _:None,
        memory_root=tmp_path)
    memory=first_aid.load_memory('GUID-1','Aarr',tmp_path)
    assert memory.skill==73 and memory.skill_observed


def test_stack_of_20_best_bandages_then_sell_the_spare_cloth():
    """Live: Heavy Linen known, yet Linen Bandages were made from odd cloth,
    and spare linen was never sold."""
    def supply(linen, heavy_linen_stock):
        counts = [0]*14
        counts[1] = heavy_linen_stock
        return NS(bandage_rank=2, cloth_totals=(linen, 0, 0, 0, 0, 0, 0),
                  bandage_totals=tuple(counts), first_aid_skill=100, first_aid_cap=150)
    assert first_aid.craftable_rank(supply(3, 0)) == 2
    assert first_aid.craftable_rank(supply(1, 0)) is None
    assert first_aid.cloth_needed(supply(30, 12))[0] == 16      # 8 more Heavy Linen
    assert not first_aid.first_aid_sale_allowed(NS(item_id=2589, quantity=20), supply(30, 12))  # 10 left < 16
    assert first_aid.first_aid_sale_allowed(NS(item_id=2589, quantity=14), supply(30, 12))      # 16 left
    assert first_aid.first_aid_sale_allowed(NS(item_id=2589, quantity=20), supply(30, 20))      # stack full


def test_new_trainer_rank_overrides_the_distance_deferral(monkeypatch, tmp_path):
    """Live 20261218-045852: skill 42 (Heavy Linen at 40), Neela 437y off, deferred."""
    first_aid.save_memory('GUID-1', 'Aarr', first_aid.FirstAidMemory(
        True, 0.0, 12, 33, True), tmp_path)
    visits, logs = [], []
    monkeypatch.setattr(first_aid, 'visit_service_npc', lambda **kw: visits.append(kw))
    scene = lambda: (NS(player=NS(level=13, guid='GUID-1', name='Aarr'),
                        mage_supplies=NS(first_aid_skill=42)),
                     NS(position=Vec3(2200.0, 200.0, 30.0), map_id=0))
    try:
        first_aid.first_aid_phase(
            NS(_hunt_memory={}), cap=lambda: scene()[0], driver=object(),
            location=scene, pid=1, nav=object(),
            db=Spawns({5759: [Vec3(3200., 200., 30.)]}),
            hud=NS(set=lambda **kw: None), set_native_status=lambda kind: None,
            report={}, log=logs.append, memory_root=tmp_path, clock=lambda: 10**6)
    except Exception:
        pass
    assert visits
    assert any('passed a new trainer rank since the audit at 33' in line for line in logs)


def test_the_odd_linen_is_kept_while_more_bandages_are_wanted():
    # Live 20261219-170129: 1 linen left, skill 56/150, 10 Heavy Linen: it was sold.
    odd = NS(bandage_rank=2, cloth_totals=(1, 0, 0, 0, 0, 0, 0),
             bandage_totals=(0, 10) + (0,)*12, first_aid_skill=56, first_aid_cap=150)
    assert first_aid.first_aid_sale_allowed(NS(item_id=2589, quantity=1), odd) is False
    done = NS(bandage_rank=2, cloth_totals=(1, 0, 0, 0, 0, 0, 0),
              bandage_totals=(0, 20) + (0,)*12, first_aid_skill=100, first_aid_cap=150)
    assert first_aid.first_aid_sale_allowed(NS(item_id=2589, quantity=1), done) is True
