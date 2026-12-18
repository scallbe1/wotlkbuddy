"""Live 20261218-001901: a Wandering Spirit kept walking past a Bleeding
Horror, each watch ended 'guard or patrol changed', and Rear Guard Patrol was
parked as a fight he could not win."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.encounter import patient_guard_pull
from wotlkbuddy.questing.hunt_routes import transient_pull_interruption


def mob(guid, level=10, classification='normal'):
    return NS(guid=guid, entry=1529, level=level, classification=classification,
              health=198, max_health=198)


def test_second_spoiled_watch_takes_the_pull():
    state = NS(player=NS(level=12, health=207, max_health=207))
    driver, logs = NS(), []
    chosen, spirit = mob('h'), mob('s')
    assert patient_guard_pull(state, chosen, [chosen, spirit], driver, logs.append) is None
    taken = patient_guard_pull(state, chosen, [chosen, spirit], driver, logs.append)
    assert taken == (chosen, spirit)
    assert 'Patrol has not isolated this target twice' in logs[-1]


def test_an_elite_nearby_still_waits():
    state = NS(player=NS(level=12, health=207, max_health=207))
    driver = NS()
    chosen, elite = mob('h'), mob('e', level=14, classification='elite')
    for _ in range(3):
        assert patient_guard_pull(state, chosen, [chosen, elite], driver, lambda _: None) is None


def test_a_spoiled_watch_is_not_a_fight_he_cannot_win():
    assert transient_pull_interruption('Quest pull rejected: guard or patrol changed, reobserve')
