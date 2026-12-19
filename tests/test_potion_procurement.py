from types import SimpleNamespace as NS

from wotlkbuddy.questing.potion_catalog import PotionVendor
from wotlkbuddy.questing.potion_procurement import (DEFAULT,best_rank_first,
    buy_from_potion_vendor,choose_offer,decline_reason,healthy_enough_for_trip,
    refill_kinds,refill_open_shop,supply_radius,visit_potion_supplier)


def offer(index,item,price,level=3,stock=-1):
    return NS(index=index,item=item,price=price,level=level,stock=stock,usable=True)


def frame(level=13,*,health=1,mana=1,cash=10000,mana_user=True,offers=()):
    stacks=[NS(item=858,quantity=health,level=3),NS(item=2455,quantity=mana,level=5)]
    return NS(truncated=False,merchant_open=True,
        player=NS(level=level,guid='owner',target_guid='0xF130000001000001'),
        resources=NS(money_copper=cash,free_bag_slots=10),
        potion_inventory=NS(bag_complete=True,shop_complete=True,uses_mana=mana_user,
                            stacks=tuple(stacks),offers=offers))


def test_level_threshold_reserve_usable_rank_and_mana_class():
    offers=(offer(1,858,40),offer(2,929,100,12),offer(3,3385,50,14),offer(4,2455,30,5))
    assert refill_kinds(frame(9))==()
    assert refill_kinds(frame(health=6,mana=6))==()
    # Three potions is no longer a full stack: any town visit tops it up.
    assert refill_kinds(frame(health=3,mana=6))==('health',)
    assert refill_kinds(frame(mana_user=False))==('health',)
    s=frame(offers=offers)
    assert choose_offer(s,refill_kinds(s),100).item==929
    assert choose_offer(s,refill_kinds(s),45).item==858
    assert choose_offer(frame(cash=1000,offers=offers),('health',),100) is None
    assert choose_offer(s,('mana',),100).item==2455


def test_purchase_verifies_exact_item_and_cash_and_fills_target():
    offers=(offer(1,858,40),)
    start=frame(health=2,offers=offers)
    after=frame(health=3,cash=9960,offers=offers)
    frames=iter([start,after])
    commands=[]
    end,spent=refill_open_shop(start,driver=NS(chat=commands.append),
                    fresh=lambda _:next(frames),log=lambda _:None,budget=40,kinds=('health',))
    assert spent==40 and end is after
    assert commands==['/wbtbuypotion 1 858 40 0xF130000001000001 1000']


def test_run_start_walks_to_a_supplier_even_for_a_short_stack():
    assert supply_radius({'health':3},('health',),town=True,policy=DEFAULT,start=True)==DEFAULT.trip_radius


def test_an_empty_healing_stack_justifies_a_trip_even_with_mana_potions():
    assert supply_radius({'health':0,'mana':3},('health','mana'),town=False,policy=DEFAULT)==DEFAULT.trip_radius


def test_only_an_empty_reserve_justifies_a_supply_trip():
    assert supply_radius({'health':0},('health',),town=False,policy=DEFAULT)==DEFAULT.trip_radius
    assert supply_radius({'health':1},('health',),town=False,policy=DEFAULT)==DEFAULT.local_radius
    assert supply_radius({'health':0},('health',),town=True,policy=DEFAULT)==DEFAULT.local_radius


def test_a_supply_trip_prefers_the_bigger_potion_over_the_closer_vendor():
    lesser=(NS(entry=2140),'Edwin Harly',(PotionVendor(2140,'Edwin Harly',858,3,100,3),))
    better=(NS(entry=3534),'Wallace the Blind',(PotionVendor(3534,'Wallace the Blind',929,12,300,2),))
    weak=(NS(entry=1),'Minor Stockist',(PotionVendor(1,'Minor Stockist',118,1,20,5),))
    assert best_rank_first((lesser,better))[0][1]=='Wallace the Blind'
    assert best_rank_first((lesser,weak))[0][1]=='Edwin Harly'
    assert best_rank_first((lesser,))==(lesser,)


def test_a_supply_trip_waits_until_healing_is_not_urgent():
    def walker(health):
        return NS(player=NS(health=health,max_health=317))
    assert not healthy_enough_for_trip(walker(150),DEFAULT)
    assert healthy_enough_for_trip(walker(200),DEFAULT)


def test_a_supplier_visit_purchases_inside_the_town_service_trip(monkeypatch):
    from wotlkbuddy.questing import potion_procurement,service_travel
    calls=[]
    def fake_visit(**kwargs):
        calls.append(kwargs)
        kwargs['service'](NS())
    def fake_buy(state,**kwargs):
        assert kwargs['npc_id']==3534 and kwargs['budget']==1600
        calls.append('bought')
        return state,300
    monkeypatch.setattr(service_travel,'visit_service_npc',fake_visit)
    monkeypatch.setattr(potion_procurement,'buy_from_potion_vendor',fake_buy)
    spent=visit_potion_supplier((NS(entry=3534,position='silverpine'),'Wallace the Blind',()),
        cap=lambda:NS(),driver=NS(),nav=NS(),db=NS(),pid=1,log=lambda _:None,
        budget=1600,kinds=('health',))
    assert spent==300 and calls[1]=='bought'
    assert calls[0]['destination_hint']=='silverpine'


class Clock:
    """A monotonic stand-in the test can advance between attempts."""

    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value


def trip_state(potions=0, level=15):
    return NS(truncated=False, merchant_open=False, trainer_open=False, loot_open=False,
              dialog=NS(kind='none'),
              player=NS(level=level, guid='owner', health=200, max_health=317,
                        dead=False, in_combat=False),
              resources=NS(money_copper=20000, free_bag_slots=10),
              potion_inventory=NS(bag_complete=True, shop_complete=True, uses_mana=True,
                                  stacks=(NS(item=858, quantity=potions, level=3),
                                          NS(item=2455, quantity=3, level=5)),
                                  offers=()))


def wire_trip(monkeypatch, visit, attempts):
    """Stand in for the catalog, the world query and the walk itself."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import potion_procurement
    from wotlkbuddy.live import world_position

    vendor = PotionVendor(entry=9001, name='Ambermill Supplier', item=929,
                          required_level=12, price=300, stock=2)

    def counted(target, **kwargs):
        attempts.append(target[1])
        return visit(**kwargs)

    monkeypatch.setattr(potion_procurement, 'catalog_path', lambda db: 'catalog')
    monkeypatch.setattr(potion_procurement, 'load_catalog', lambda path: (vendor,))
    monkeypatch.setattr(potion_procurement, 'local_suppliers',
                        lambda *a, **k: [(NS(entry=9001, position=Vec3(-755.0, 1497.0, 17.0)),
                                          'Ambermill Supplier', (vendor,))])
    monkeypatch.setattr(potion_procurement, 'visit_potion_supplier', counted)
    monkeypatch.setattr(world_position, 'verified_live_position',
                        lambda state, pid: (pid, NS(map_id=0,
                            position=Vec3(425.0, 1099.0, 100.0))))
    return potion_procurement


def test_an_interrupted_trip_does_not_spend_the_visit_cooldown(monkeypatch):
    # Live: the trip started, combat caught him on the road, he died, and the
    # run ended still holding zero healing potions because the cooldown had
    # already been paid for a walk that never happened.
    from wotlkbuddy.live.control import LiveControlError

    def died(**kwargs):
        raise LiveControlError('Verified death')

    attempts = []
    module = wire_trip(monkeypatch, died, attempts)
    clock = Clock()
    memory = {}
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory=memory)
    for _ in range(2):
        try:
            module.replenish_local_potions(cap=lambda: trip_state(), driver=driver,
                nav=NS(), db=NS(), pid=1, log=lambda _: None, now=clock)
        except LiveControlError:
            pass
    assert attempts == ['Ambermill Supplier', 'Ambermill Supplier']
    assert memory == {}


def test_a_completed_trip_waits_out_the_visit_cooldown(monkeypatch):
    attempts = []
    module = wire_trip(monkeypatch, lambda **kwargs: 300, attempts)
    clock = Clock()
    memory = {}
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory=memory)
    assert module.replenish_local_potions(cap=lambda: trip_state(), driver=driver,
        nav=NS(), db=NS(), pid=1, log=lambda _: None, now=clock) == 300
    clock.value += 300
    assert module.replenish_local_potions(cap=lambda: trip_state(), driver=driver,
        nav=NS(), db=NS(), pid=1, log=lambda _: None, now=clock) == 0
    assert attempts == ['Ambermill Supplier']
    assert memory == {'owner': 1600.0}


def test_an_unreachable_vendor_is_tried_again_soon(monkeypatch):
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable

    def unreachable(**kwargs):
        raise NpcTargetUnavailable('no route')

    attempts = []
    module = wire_trip(monkeypatch, unreachable, attempts)
    clock = Clock()
    memory = {}
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory=memory)
    for value in (1000.0, 1061.0):
        clock.value = value
        assert module.replenish_local_potions(cap=lambda: trip_state(), driver=driver,
            nav=NS(), db=NS(), pid=1, log=lambda _: None, now=clock) == 0
    assert attempts == ['Ambermill Supplier', 'Ambermill Supplier']
    # Each failed attempt pays only the short retry, stamped when it fails.
    assert memory == {'owner': 1121.0}


def wire_two_suppliers(monkeypatch, visit):
    """Two ranked vendors: the best one is the one with the blocked road."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import potion_procurement
    from wotlkbuddy.live import world_position

    wallace = PotionVendor(entry=3534, name='Wallace the Blind', item=929,
                           required_level=12, price=300, stock=3)
    edwin = PotionVendor(entry=2140, name='Edwin Harly', item=858,
                         required_level=4, price=100, stock=3)
    wallace_spot = NS(entry=3534, position=Vec3(-755.0, 1497.0, 17.0))
    edwin_spot = NS(entry=2140, position=Vec3(-420.0, 1210.0, 62.0))
    options = [(wallace_spot, 'Wallace the Blind', (wallace,)),
               (edwin_spot, 'Edwin Harly', (edwin,))]
    attempts = []

    def counted(target, **kwargs):
        attempts.append(target[1])
        return visit(target[1], **kwargs)

    monkeypatch.setattr(potion_procurement, 'catalog_path', lambda db: 'catalog')
    monkeypatch.setattr(potion_procurement, 'load_catalog', lambda path: (wallace, edwin))
    monkeypatch.setattr(potion_procurement, 'local_suppliers', lambda *a, **k: options)
    monkeypatch.setattr(potion_procurement, 'visit_potion_supplier', counted)
    monkeypatch.setattr(world_position, 'verified_live_position',
                        lambda state, pid: (pid, NS(map_id=0, position=Vec3(-364.0, 1199.0, 65.0))))
    return potion_procurement, attempts


def test_a_blocked_vendor_does_not_abandon_the_potion_trip(monkeypatch):
    from wotlkbuddy.questing import vendor_roads
    monkeypatch.setattr(vendor_roads, 'gates', lambda path=None: {3534: 28})  # a level-gated road
    # Live: the walk to the best-ranked vendor was stopped by a known elite
    # patrol, and the errand gave up on potions entirely instead of buying from
    # the next usable rank -- which was the closer vendor.
    from wotlkbuddy.questing.npc_visit import NpcTargetUnavailable

    def blocked_then_bought(name, **kwargs):
        if name == 'Wallace the Blind':
            raise NpcTargetUnavailable('blocking encounter has no verified positions')
        return 300

    module, attempts = wire_two_suppliers(monkeypatch, blocked_then_bought)
    memory = {}
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory=memory)
    # Level 28 keeps this scenario's premise: the road to the best-ranked vendor
    # is open, so he is chosen first and the test is about the blocked visit.
    spent = module.replenish_local_potions(cap=lambda: trip_state(level=28), driver=driver,
        nav=NS(), db=NS(), pid=1, log=lambda _: None, now=Clock())
    assert spent == 300
    assert attempts == ['Wallace the Blind', 'Edwin Harly']
    assert memory == {'owner': 1600.0}


def test_a_held_vendor_road_yields_to_the_open_one(monkeypatch):
    from wotlkbuddy.questing import vendor_roads
    monkeypatch.setattr(vendor_roads, 'gates', lambda path=None: {3534: 28})  # a level-gated road
    # Live: at level 16 the trip to Wallace the Blind spent minutes on
    # `rejected route: hostile clearance` short of the camp, and at 17 three
    # walks along that road ended in three deaths at the Dalaran Apprentice
    # camps. Below its level a held road is not walked at all.
    def bought(name, **kwargs):
        return 300 if name == 'Wallace the Blind' else 100

    module, attempts = wire_two_suppliers(monkeypatch, bought)
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory={})
    notes = []
    spent = module.replenish_local_potions(cap=lambda: trip_state(level=16), driver=driver,
        nav=NS(), db=NS(), pid=1, log=notes.append, now=Clock())
    assert attempts == ['Edwin Harly']
    assert spent == 100
    assert any('Vendor road held until level 28: Wallace the Blind' in note
               for note in notes)

    attempts.clear()
    driver.potion_procurement_memory.clear()
    spent = module.replenish_local_potions(cap=lambda: trip_state(level=28), driver=driver,
        nav=NS(), db=NS(), pid=1, log=lambda _: None, now=Clock())
    assert attempts == ['Wallace the Blind', 'Edwin Harly']
    assert spent == 400


def test_decline_reason_stays_quiet_when_the_shop_can_serve_us():
    assert decline_reason(frame(health=0, offers=[offer(1, 858, 100)]),
                          ('health',), 5000) == ''


def test_decline_reason_names_the_shelf_condition():
    assert decline_reason(frame(health=0, offers=[offer(1, 858, 100, stock=0)]),
                          ('health',), 5000) == 'healing potion 858 is out of stock'
    assert decline_reason(frame(health=0, offers=[offer(1, 929, 300, level=30)]),
                          ('health',), 5000, DEFAULT) == 'healing potion 929 requires level 30'
    assert 'above the 50c spend limit' in decline_reason(
        frame(health=0, offers=[offer(1, 858, 100)]), ('health',), 50)


class ShopWorld:
    """One merchant's telemetry, a clock the sleeps advance, and a close button."""

    def __init__(self, *, shop_complete, offers=(), cash=20000, free_slots=10):
        self.template = NS(
            truncated=False, merchant_open=True, trainer_open=False, loot_open=False,
            dialog=NS(kind='none'),
            player=NS(level=16, guid='owner', health=200, max_health=317, dead=False,
                      in_combat=False, target_guid='0xF13000085C000001',
                      target_name='Edwin Harly'),
            resources=NS(money_copper=cash, free_bag_slots=free_slots, class_token='MAGE'),
            potion_inventory=NS(bag_complete=True, shop_complete=shop_complete,
                                uses_mana=True, stacks=(), offers=tuple(offers)))
        self.sequence = 0
        self.commands = []
        self.clock = 1000.0

    def capture(self):
        self.sequence += 1
        return NS(sequence=self.sequence, **vars(self.template))

    def sleep(self, seconds):
        self.clock += seconds

    def now(self):
        return self.clock

    def emergency_stop_requested(self):
        return False

    def wow_is_foreground(self):
        return True

    def chat(self, text):
        self.commands.append(text)
        if text == '/click MerchantFrameCloseButton':
            self.template.merchant_open = False


def buy_at_edwin(world, budget, monkeypatch):
    from wotlkbuddy.questing import quest_vendor
    monkeypatch.setattr(quest_vendor, 'open_purchase_window',
                        lambda state, *, driver, fresh: state)
    notes = []
    _, spent = buy_from_potion_vendor(world.capture(), npc_name='Edwin Harly', npc_id=2140,
                                      cap=world.capture, driver=world, log=notes.append,
                                      budget=budget, kinds=('health',),
                                      sleep=world.sleep, now=world.now)
    return spent, notes


def test_a_shop_we_cannot_read_yet_says_why_it_sold_nothing(monkeypatch):
    world = ShopWorld(shop_complete=False)
    spent, notes = buy_at_edwin(world, 5000, monkeypatch)
    assert spent == 0
    assert any('Potion purchase declined at Edwin Harly: merchant contents not '
               'observed yet' in note for note in notes)
    assert world.commands[-1] == '/click MerchantFrameCloseButton'


def test_a_price_we_cannot_reach_is_named_in_stead_of_silence(monkeypatch):
    world = ShopWorld(shop_complete=True, offers=[offer(1, 858, 100)])
    spent, notes = buy_at_edwin(world, 50, monkeypatch)
    assert spent == 0
    assert any('healing potion 858 costs 100c above the 50c spend limit' in note
               for note in notes)


def test_a_bought_supply_trip_liquidates_at_the_same_vendor(monkeypatch):
    from wotlkbuddy.questing import merchant, potion_procurement, service_travel
    seen = []
    monkeypatch.setattr(service_travel, 'visit_service_npc',
                        lambda **kwargs: kwargs['service'](NS()))
    monkeypatch.setattr(potion_procurement, 'buy_from_potion_vendor',
                        lambda state, **kwargs: (state, 300))
    monkeypatch.setattr(merchant, 'sell_at_verified_merchant', lambda **kwargs: (
        seen.append(kwargs), NS(items_sold=((818, 1, 2, 40),), copper_received=40,
                                before_free=1, after_free=2))[1])
    notes = []
    spent = visit_potion_supplier((NS(entry=3534, position='silverpine'), 'Wallace the Blind', ()),
                                  cap=lambda: NS(), driver=NS(), nav=NS(), db=NS(), pid=1,
                                  log=notes.append, budget=1600, kinds=('health',), profile=NS())
    assert spent == 300
    assert seen[0]['npc_name'] == 'Wallace the Blind' and seen[0]['npc_id'] == 3534
    assert any('Vendor sale at Wallace the Blind: 1 item(s), 40c gained, '
               'free bag slots 1 -> 2' in note for note in notes)


def test_a_refused_sale_does_not_lose_the_potions_we_bought(monkeypatch):
    from wotlkbuddy.questing import merchant, potion_procurement, service_travel
    from wotlkbuddy.questing.merchant import MerchantUnavailable
    monkeypatch.setattr(service_travel, 'visit_service_npc',
                        lambda **kwargs: kwargs['service'](NS()))
    monkeypatch.setattr(potion_procurement, 'buy_from_potion_vendor',
                        lambda state, **kwargs: (state, 300))

    def refuse(**kwargs):
        raise MerchantUnavailable('Edwin Harly: merchant target changed')
    monkeypatch.setattr(merchant, 'sell_at_verified_merchant', refuse)
    notes = []
    spent = visit_potion_supplier((NS(entry=2140, position='silverpine'), 'Edwin Harly', ()),
                                  cap=lambda: NS(), driver=NS(), nav=NS(), db=NS(), pid=1,
                                  log=notes.append, budget=1600, kinds=('health',), profile=NS())
    assert spent == 300
    assert any('Vendor sale skipped at Edwin Harly' in note and 'merchant target changed' in note
               for note in notes)


def test_a_trip_without_a_profile_buys_and_leaves(monkeypatch):
    from wotlkbuddy.questing import merchant, potion_procurement, service_travel
    monkeypatch.setattr(service_travel, 'visit_service_npc',
                        lambda **kwargs: kwargs['service'](NS()))
    monkeypatch.setattr(potion_procurement, 'buy_from_potion_vendor',
                        lambda state, **kwargs: (state, 300))
    monkeypatch.setattr(merchant, 'sell_at_verified_merchant',
                        lambda **kwargs: (_ for _ in ()).throw(AssertionError('sold without a profile')))
    spent = visit_potion_supplier((NS(entry=3534, position='silverpine'), 'Wallace the Blind', ()),
                                  cap=lambda: NS(), driver=NS(), nav=NS(), db=NS(), pid=1,
                                  log=lambda _: None, budget=1600, kinds=('health',))
    assert spent == 300


def test_bandages_on_hand_keep_the_mage_on_the_quest_instead_of_a_potion_trip(monkeypatch):
    """Live: zero health potions turned the mage around halfway through the
    Arugal's Folly cave for a 579 y walk while he carried a stack of bandages."""
    attempts, notes = [], []
    module = wire_trip(monkeypatch, lambda **kwargs: 300, attempts)
    everyone = module.local_suppliers
    # The supplier stands ~650 y away: only a trip-sized search reaches him.
    monkeypatch.setattr(module, 'local_suppliers', lambda *a, radius, **k:
                        everyone(*a, radius=radius, **k) if radius > 650 else [])
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory={})
    def with_bandages():
        state = trip_state()
        state.mage_supplies = NS(bandage_totals=(0, 12) + (0,) * 12)
        return state
    module.replenish_local_potions(cap=with_bandages, driver=driver, nav=NS(), db=NS(), pid=1,
                                   log=notes.append, now=Clock())
    assert attempts == []   # the 'Ambermill Supplier' is ~650 y away: no trip
    module.replenish_local_potions(cap=lambda: trip_state(), driver=driver, nav=NS(), db=NS(),
                                   pid=1, log=notes.append, now=Clock())
    assert attempts == ['Ambermill Supplier']   # no bandages: the trip still happens


def test_an_empty_shelf_is_not_walked_back_to(monkeypatch):
    attempts, notes = [], []
    module = wire_trip(monkeypatch, lambda **kwargs: 0, attempts)
    driver = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
                potion_procurement_memory={}, empty_potion_shelves={9001: 10_000.})
    module.replenish_local_potions(cap=lambda: trip_state(), driver=driver, nav=NS(), db=NS(), pid=1,
                                   log=notes.append, now=Clock())
    assert attempts == [] and any('shelf was empty' in n for n in notes)


def test_an_empty_shelf_is_remembered_across_drivers(monkeypatch):
    """Live 20261212-035834: run-start found the shelf empty; the quest loop's
    driver walked 236y back to the same vendor two minutes later."""
    attempts, notes = [], []
    module = wire_trip(monkeypatch, lambda **kwargs: 0, attempts)
    start = NS(empty_potion_shelves={9001: 10_000.})
    module.empty_shelves(start)
    loop = NS(emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True,
              potion_procurement_memory={})
    module.replenish_local_potions(cap=lambda: trip_state(), driver=loop, nav=NS(), db=NS(), pid=1,
                                   log=notes.append, now=Clock())
    assert attempts == [] and any('shelf was empty' in n for n in notes)


def test_an_empty_shelf_does_not_start_a_2000_yard_walk_to_the_next(monkeypatch):
    """Live 20261212-042019: Edwin Harly was empty, so the errand walked on
    toward Selina Weston 2244y away, with Ivar's Head still undelivered."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import potion_procurement as module
    from wotlkbuddy.live import world_position
    here = Vec3(510.0, 1635.0, 126.0)
    monkeypatch.setattr(world_position, 'verified_live_position',
                        lambda state, pid: (pid, NS(map_id=0, position=here)))
    visited, notes = [], []
    monkeypatch.setattr(module, 'visit_potion_supplier',
                        lambda target, **kw: visited.append(target[1]) or 0)
    monkeypatch.setattr(module, 'inventory_counts', lambda state: {'health': 0, 'mana': 4})
    edwin = (NS(entry=2140, position=Vec3(549.6, 1603.0, 128.6)), 'Edwin Harly', ())
    near = (NS(entry=1, position=Vec3(560.0, 1610.0, 128.0)), 'Next Door', ())
    selina = (NS(entry=3548, position=Vec3(2250.0, 250.0, 34.0)), 'Selina Weston', ())
    module._visit_suppliers([edwin, selina], 0, 1000, cap=lambda: None, driver=NS(), nav=NS(),
                            db=NS(), pid=7, log=notes.append, kinds=('health',),
                            policy=module.DEFAULT, profile=None)
    assert visited == ['Edwin Harly'] and 'not walking on' in notes[-1]
    visited.clear()
    module._visit_suppliers([edwin, near], 0, 1000, cap=lambda: None, driver=NS(), nav=NS(),
                            db=NS(), pid=7, log=notes.append, kinds=('health',),
                            policy=module.DEFAULT, profile=None)
    assert visited == ['Edwin Harly', 'Next Door']


def test_at_run_start_one_potion_is_not_a_stock_and_the_trip_goes_on(monkeypatch):
    """Live 20261219-170129: Edwin Harly had one Lesser Healing Potion left; he
    left town with it, used it in the first hard fight and died twice."""
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import potion_procurement as module
    from wotlkbuddy.live import world_position
    here = Vec3(510.0, 1635.0, 126.0)
    monkeypatch.setattr(world_position, 'verified_live_position',
                        lambda state, pid: (pid, NS(map_id=0, position=here)))
    visited, notes, held = [], [], {'health': 1}
    monkeypatch.setattr(module, 'visit_potion_supplier',
                        lambda target, **kw: visited.append(target[1]) or 0)
    monkeypatch.setattr(module, 'inventory_counts', lambda state: dict(held))
    edwin = (NS(entry=2140, position=Vec3(549.6, 1603.0, 128.6)), 'Edwin Harly', ())
    wallace = (NS(entry=3534, position=Vec3(-700.0, 1500.0, 17.0)), 'Wallace the Blind', ())
    module._visit_suppliers([edwin, wallace], 0, 1000, cap=lambda: None, driver=NS(), nav=NS(),
                            db=NS(), pid=7, log=notes.append, kinds=('health',),
                            policy=module.DEFAULT, profile=None, start=True)
    assert visited == ['Edwin Harly', 'Wallace the Blind']
    assert any('below 3, trying the next supplier' in n for n in notes)
    visited.clear()
    held['health'] = 3
    module._visit_suppliers([edwin, wallace], 0, 1000, cap=lambda: None, driver=NS(), nav=NS(),
                            db=NS(), pid=7, log=notes.append, kinds=('health',),
                            policy=module.DEFAULT, profile=None, start=True)
    assert visited == ['Edwin Harly']
    visited.clear()
    held['health'] = 1                                   # away from town: one potion is a stack
    module._visit_suppliers([edwin, wallace], 0, 1000, cap=lambda: None, driver=NS(), nav=NS(),
                            db=NS(), pid=7, log=notes.append, kinds=('health',),
                            policy=module.DEFAULT, profile=None)
    assert visited == ['Edwin Harly']
