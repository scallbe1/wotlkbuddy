"""Live 20261220-122215: the Corpse Laden Boat hand-in and the add that was never sheeped."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3


def test_an_add_scratched_by_frost_nova_can_still_be_sheeped():
    from wotlkbuddy.combat.crowd_control import control_worthy
    assert control_worthy(NS(health=253, max_health=273, entry_id=1779))   # one Nova's worth
    assert not control_worthy(NS(health=180, max_health=273, entry_id=1779))  # real damage banked


def frames(*names):
    """fresh() handing out frames whose hovered name follows `names`."""
    queue = list(names)
    waited = []
    def fresh(state, delay=.2):
        waited.append(delay)
        return NS(mouse_world_name=queue.pop(0))
    return fresh, waited


def test_a_fading_tooltip_from_the_point_before_is_not_a_hover():
    from wotlkbuddy.live.world_mouse import steady_hover, HOVER_HOLD_SECONDS
    fresh, waited = frames('', '')
    _, steady = steady_hover(NS(), 'Corpse Laden Boat', fresh=fresh)
    assert not steady and waited[0] >= HOVER_HOLD_SECONDS >= 1.
    fresh, _ = frames('Corpse Laden Boat', 'Corpse Laden Boat')
    assert steady_hover(NS(), 'Corpse Laden Boat', fresh=fresh)[1]


class Keys:
    def __init__(self):
        self.events = []
    def key_down(self, code):
        self.events.append(('down', code))
    def key_up(self, code):
        self.events.append(('up', code))


def test_a_click_that_walks_him_away_is_stopped_and_explained():
    from wotlkbuddy.questing.object_rewards import click_drift_watch
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    spots = iter([Vec3(688., 996., 35.), Vec3(689., 996., 35.), Vec3(700., 985., 31.)])
    keys = Keys()
    watched = click_drift_watch(lambda: NS(), lambda s: (1, NS(position=next(spots))),
                                Vec3(688., 996., 35.), NS(keyboard=keys))
    watched()
    watched()                                   # a yard: the click turning him is fine
    with pytest.raises(EncounterRouteUnavailable, match='walked him .*Click-to-Move'):
        watched()
    assert keys.events == [('down', 0x1F), ('up', 0x1F)]


def test_failed_click_points_are_remembered_per_object():
    from wotlkbuddy.questing.object_rewards import failed_clicks
    driver = NS()
    failed_clicks(driver, 7).add((.5, .56))
    assert failed_clicks(driver, 7) == {(.5, .56)} and failed_clicks(driver, 8) == set()


def test_a_blocked_last_step_within_reach_of_the_object_counts_as_arrived():
    from wotlkbuddy.questing.gameobject_quests import within_reach_of
    boat = Vec3(689.52, 995.65, 33.53)
    bank = NS(position=Vec3(692.05, 999.25, 35.49), z=35.49)
    blocked = RuntimeError('Short GameObject route blocked by navmesh geometry')
    assert within_reach_of(boat, bank, blocked)
    far = NS(position=Vec3(700., 1005., 35.), z=35.)
    assert not within_reach_of(boat, far, blocked)
    assert not within_reach_of(boat, bank, RuntimeError('GameObject navigation time budget exhausted'))


def test_the_blocked_step_onto_the_boat_ends_the_walk_on_the_bank():
    from wotlkbuddy.questing.gameobject_quests import travel_or_reach
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    boat = Vec3(689.52, 995.65, 33.53)
    bank = NS(position=Vec3(692.05, 999.25, 35.49), z=35.49)
    def blocked(trust=False):
        raise EncounterRouteUnavailable('Short GameObject route blocked by navmesh geometry')
    logs = []
    assert travel_or_reach(boat, bank, logs.append, blocked) is None
    assert 'within reach to use it' in logs[-1]
    far = NS(position=Vec3(720., 1005., 35.), z=35.)
    with pytest.raises(EncounterRouteUnavailable):
        travel_or_reach(boat, far, logs.append, blocked)
    assert travel_or_reach(boat, far, logs.append, lambda trust=False: 'report') == 'report'


def test_a_short_straight_leg_the_ray_calls_blocked_is_walked_on_one_floor():
    # Live 20261220-213718: the Cantation of Manifestation 7.5 y away was
    # 'blocked' from all eight sides; the quest was set aside.
    from wotlkbuddy.questing.gameobject_quests import travel_or_reach, walkable_short_leg
    from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable
    book = Vec3(1813.6, 50.2, -46.3)
    here = NS(position=Vec3(1806.5, 52.0, -48.0), z=-48.0)
    calls = []
    def segment(trust=False):
        calls.append(trust)
        if not trust:
            raise EncounterRouteUnavailable('Short GameObject route blocked by navmesh geometry')
        return 'walked'
    assert travel_or_reach(book, here, print, segment) == 'walked' and calls == [False, True]
    assert walkable_short_leg(Vec3(0, 0, 0), Vec3(8, 0, 1.5))
    assert walkable_short_leg(Vec3(-24.7, 1369.8, 61.5), Vec3(-22.5, 1354.5, 59.65))  # the crate
    assert not walkable_short_leg(Vec3(0, 0, 0), Vec3(26, 0, 0))     # too long to trust
    assert not walkable_short_leg(Vec3(0, 0, 0), Vec3(5, 0, 3))      # another floor or a drop
    def other(trust=False):
        raise EncounterRouteUnavailable('GameObject navigation time budget exhausted')
    with pytest.raises(EncounterRouteUnavailable, match='time budget'):
        travel_or_reach(book, here, print, other)
