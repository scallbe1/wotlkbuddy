"""Rest only when the next fight needs it; eat and drink together; bounded spot search."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.encounter_reserve import EncounterReserve, next_fight_mana
from wotlkbuddy.combat.mage_supplies import SupplySession, enough_for_next_fight
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.hunt_routes import alternate_hunt_routes

BAR = (NS(name='Fireball', spell_id=3140), NS(name='Frostbolt', spell_id=837),
       NS(name='Fire Blast', spell_id=2137), NS(name='Frost Nova', spell_id=122))


def tras(mana, health=377):
    return NS(action_spells=BAR, resources=NS(mana=mana, max_mana=993),
              player=NS(health=health, max_health=377))


def test_next_fight_need_comes_from_the_spells_on_the_bar():
    need = next_fight_mana(tras(900), EncounterReserve())
    assert need == int((3*95+75+55)*1.25)            # 518
    assert next_fight_mana(tras(900), EncounterReserve(pressure=1)) == int((3*95+75+55)*1.25*2)


def test_no_drink_when_mana_covers_the_next_fight():
    logs = []
    assert enough_for_next_fight(tras(600), EncounterReserve(), logs.append)
    assert 'covers the next fight' in logs[0]
    assert not enough_for_next_fight(tras(400), EncounterReserve(), logs.append)
    assert not enough_for_next_fight(tras(900, health=200), EncounterReserve(), logs.append)


def test_food_starts_with_the_drink_when_both_are_low():
    chats = []
    supply = NS(food_count=5, water_count=5, food_bag=1, food_slot=3, food_item_id=1113)
    state = NS(mage_supplies=supply, resources=NS(mana=200, max_mana=993),
               player=NS(health=150, max_health=377), sequence=1)
    session = SupplySession(capture=lambda: NS(**{**state.__dict__, 'sequence': 2}),
                            driver=NS(chat=chats.append), guid='g', sleep=lambda s: None,
                            log=lambda _: None)
    session.guard = lambda s: None
    session.start_meal(state, .9, .6)
    assert chats == ['/use 1 3']
    chats.clear()
    full = NS(**{**state.__dict__, 'player': NS(health=377, max_health=377)})
    session.start_meal(full, .9, .6)
    assert chats == []


def test_firing_spot_search_stops_at_its_deadline():
    clock = [0.]
    calls = []
    def nearest(m, p):
        clock[0] += 1.
        calls.append(p)
        return p
    nav = NS(nearest_point=nearest, find_path=lambda m, a, b: [a, b])
    spawns = [NS(position=Vec3(100*k, 0, 0)) for k in range(1, 7)]
    alternate_hunt_routes(nav, 0, Vec3(0, -60, 0), spawns, (), {}, limit=99,
                          deadline=10., now=lambda: clock[0])
    assert len(calls) <= 24+1         # finishes the spawn it started, then stops
