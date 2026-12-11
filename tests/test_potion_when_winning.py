"""Live: two health potions at ~43% health on mobs one Fire Blast from dead."""
from types import SimpleNamespace as NS

from wotlkbuddy.combat.consumables import winning_without_potion


def frame(hp, target_hp, guid='mob'):
    return NS(player=NS(health=hp, max_health=362, target_guid=guid),
              combat_target=NS(health=target_hp, dead=False))


def test_a_fight_the_damage_race_wins_keeps_the_potion():
    memory = {}
    assert not winning_without_potion(frame(200, 191), memory, 0.)   # no trace yet
    assert winning_without_potion(frame(157, 40), memory, 5.)         # target nearly dead, ~1 s left
    assert memory['hp_trace']


def test_a_losing_race_still_drinks():
    memory = {}
    winning_without_potion(frame(250, 270), memory, 0.)
    assert not winning_without_potion(frame(150, 250), memory, 5.)    # -20 hp/s, target barely hurt


def test_a_new_target_starts_a_fresh_measurement():
    memory = {}
    winning_without_potion(frame(250, 270, 'a'), memory, 0.)
    assert not winning_without_potion(frame(157, 260, 'b'), memory, 5.)
