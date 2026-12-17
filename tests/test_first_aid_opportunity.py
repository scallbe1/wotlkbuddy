from types import SimpleNamespace as NS

from wotlkbuddy.questing.first_aid import craft_all_cloth,crafting_opportunity


def supply(cloth,stock=20,skill=80,cap=150):
    return NS(bandage_rank=2,cloth_totals=cloth,bandage_totals=(0,stock,*([0]*12)),
              first_aid_skill=skill,first_aid_cap=cap,first_aid_open=False)


def test_known_recipe_without_usable_cloth_does_not_open_profession():
    # Wool is no use before the wool recipe is learned.
    s=NS(mage_supplies=supply((0,12,0,0,0,0,0)))
    assert not crafting_opportunity(s.mage_supplies)
    assert craft_all_cloth(s,driver=None,log=lambda _:None,fresh=lambda *_:None) is s


def test_one_linen_waits_for_another_instead_of_a_plain_linen_bandage():
    assert not crafting_opportunity(supply((1,12,0,0,0,0,0),stock=0))


def test_a_full_stack_of_20_stops_crafting_once_the_recipe_is_grey():
    cloth=(4,0,0,0,0,0,0)
    assert not crafting_opportunity(supply(cloth,skill=150))
    assert not crafting_opportunity(supply(cloth,skill=100))  # Heavy Linen grey
    assert crafting_opportunity(supply(cloth,skill=80))        # still raises skill
    assert crafting_opportunity(supply(cloth,stock=19,skill=100))
