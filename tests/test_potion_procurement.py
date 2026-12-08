from types import SimpleNamespace as NS

from wotlkbuddy.horde.potion_catalog import PotionVendor
from wotlkbuddy.horde.potion_procurement import (DEFAULT,best_rank_first,
    choose_offer,healthy_enough_for_trip,refill_kinds,refill_open_shop,
    supply_radius,visit_potion_supplier)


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
    assert refill_kinds(frame(health=2,mana=2))==()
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
    from wotlkbuddy.horde import potion_procurement,service_travel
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
