"""The operator 20261227: 46 Minor potions, and 'lots of capability to harvest herbs while he quests'."""
from types import SimpleNamespace as NS

import pytest
from test_professions import Field, driver, row
from wotlkbuddy.combat.survival import why_no_potion
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.professions import catalog
from wotlkbuddy.professions.catalog import BRIARTHORN, BRUISEWEED
from wotlkbuddy.questing import patrol_hold
from wotlkbuddy.game.types import Vec3

SKILLED = dict(herb=84, herb_cap=150, alchemy=98, alchemy_cap=150, recipes=3, minor=46)


def test_potions_are_short_until_he_has_a_stack_of_better_ones():
    assert catalog.potions_short(row(**SKILLED)) and catalog.potion_herbs(row(**SKILLED)) == {BRIARTHORN, BRUISEWEED}
    held = dict(row(**SKILLED).held)
    held[858] = 20
    assert not catalog.potions_short(row(**SKILLED)._replace(held=held))
    assert not catalog.potions_short(row(alchemy=0))


def at_briarthorn(monkeypatch, yards):
    f = Field(row(**SKILLED), monkeypatch)
    f.g.short_walk = lambda *a: True
    spot = next(s for s in catalog.herb_spots() if s.zone == 'Silverpine'
                and catalog.HERB_BY_ENTRY[s.entry].item == BRIARTHORN)
    f.position = Vec3(spot.position.x+yards, spot.position.y, spot.position.z)
    return f


def test_he_looks_every_few_steps_and_says_when_he_moved(monkeypatch):
    f = at_briarthorn(monkeypatch, 90)
    asked = []
    real = f.g.on_the_way
    f.g.on_the_way = lambda s: asked.append(1) or real(s)
    assert f.g.while_walking(f.cap()) is True and f.picked
    count = len(asked)
    assert f.g.while_walking(f.cap()) is False and len(asked) == count      # not a step since
    f.combat = True
    f.position = Vec3(f.position.x+50, f.position.y, f.position.z)
    assert f.g.while_walking(f.cap()) is False and len(asked) == count


def test_round_the_place_he_quests_he_visits_each_known_spot_once(monkeypatch):
    f = at_briarthorn(monkeypatch, 60)
    f.up = lambda i: False                      # nothing grows there now
    f.g.around_here(f.cap(), lambda s: s)
    looked = set(f.g.empty)
    assert looked and all(catalog.HERB_BY_ENTRY[catalog.herb_spots()[i].entry].item in (BRIARTHORN, BRUISEWEED)
                          for i in looked)
    lines = len(f.logs)
    f.g.around_here(f.cap(), lambda s: s)
    assert set(f.g.empty) == looked and len(f.logs) == lines, 'the next cycle starts here: quest on'
    f.position = Vec3(f.position.x+400, f.position.y, f.position.z)
    f.g.around_here(f.cap(), lambda s: s)
    assert set(f.g.empty) > looked


def test_a_picked_herb_plans_the_walk_again_without_costing_a_try():
    d = driver(look_for_herbs=lambda s: True)
    with pytest.raises(LiveControlError, match='fresh Detour replan'):
        patrol_hold.herb_beside_the_way(d, None)
    assert patrol_hold.replans(d, 3) == 3 and patrol_hold.replans(d, 3) == 4
    for running in (dict(hunt_travel_kind='retreat'), dict(_withdrawing_to_rest=True)):
        patrol_hold.herb_beside_the_way(driver(look_for_herbs=lambda s: True, **running), None)
    patrol_hold.herb_beside_the_way(driver(look_for_herbs=lambda s: False), None)
    prey = NS(combat_target=NS(attackable=True, dead=False))
    patrol_hold.herb_beside_the_way(driver(look_for_herbs=lambda s: True), prey)      # going for an enemy


def test_the_log_says_why_no_potion_is_drunk():
    say = lambda *stacks: why_no_potion(NS(potion_inventory=NS(stacks=[
        NS(item=i, quantity=n, ready=r) for i, n, r in stacks])))
    assert say() == 'none in the bags'
    assert say((118, 46, True)).startswith('46 in the bags, not needed')
    assert say((118, 46, False)) == '46 in the bags, cooling down'


def test_a_trip_that_does_not_move_him_is_given_up():
    """Live 20261230-190338: twelve looks from one spot, half a minute each."""
    from types import SimpleNamespace as NS
    import pytest
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.questing import patrol_hold
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    d, count = NS(), 0
    for x in (0, 20, 40, 60, 80, 81, 82):       # he gets on, then stands
        count = patrol_hold.replans(d, count, Vec3(x, 0, 0))
    with pytest.raises(EncounterRouteUnavailable):
        patrol_hold.replans(d, count, Vec3(81, 0, 0))
    assert patrol_hold.replans(d, 0, Vec3(81, 0, 0)) == 1       # the next trip starts afresh
