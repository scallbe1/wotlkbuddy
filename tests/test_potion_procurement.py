from types import SimpleNamespace as NS

from wotlkbuddy.horde.potion_procurement import refill_kinds,choose_offer,refill_open_shop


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
