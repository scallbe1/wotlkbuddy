"""Live 20261218-001901: a Wandering Spirit kept walking past a Bleeding
Horror, each watch ended 'guard or patrol changed', and Rear Guard Patrol was
parked as a fight he could not win."""
from types import SimpleNamespace as NS

from wotlkbuddy.questing.hunt_routes import transient_pull_interruption


def mob(guid, level=10, classification='normal'):
    return NS(guid=guid, entry=1529, level=level, classification=classification,
              health=198, max_health=198)




def test_a_spoiled_watch_is_not_a_fight_he_cannot_win():
    assert transient_pull_interruption('Quest pull rejected: guard or patrol changed, reobserve')
