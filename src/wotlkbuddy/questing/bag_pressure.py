"""Mandatory loot capacity at safe boundaries, independent of class and zone."""
from contextlib import contextmanager

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.hunt_routes import EncounterRouteUnavailable

MIN_PULL_FREE_SLOTS = 2


class BagSpaceBlocked(LiveControlError):
    """No verified capacity recovery; do not resume questing."""


class BagSpaceRequired(LiveControlError):
    """Yield the current objective before initiating another pull."""
    def __init__(self, state, activity='quest hunting'):
        self.guid = state.player.guid
        self.free_slots = state.resources.free_bag_slots
        super().__init__(f'Inventory priority: {self.free_slots} free slots; suspend {activity}')


def require_activity_space(state, activity):
    """Yield optional work at a safe boundary; never interrupt active combat."""
    if not state.player.in_combat and state.resources.free_bag_slots < MIN_PULL_FREE_SLOTS:
        raise BagSpaceRequired(state, activity)


def require_pull_space(state):
    require_activity_space(state, 'quest hunting')


@contextmanager
def recover_hunt_bag_space(*, ensure_space, cap, report, log):
    """Unwind hunt state before travelling to a merchant and refreshing journal."""
    try:
        yield
    except BagSpaceRequired as exc:
        log(str(exc))
        try:
            ensure_space()
        except EncounterRouteUnavailable as error:
            raise BagSpaceBlocked(str(error)) from error
        state = cap()
        if (state.truncated or state.player.guid != exc.guid or state.player.dead
                or state.resources is None or state.player.in_combat):
            raise LiveControlError('Cannot verify safe player state after inventory recovery')
        slots = state.resources.free_bag_slots
        if slots < MIN_PULL_FREE_SLOTS:
            raise BagSpaceBlocked(f'Inventory priority: only {slots} free slots after merchant visit')
        report['bag_space_recovery'] = dict(status='recovered', before_free=exc.free_slots,
                                            after_free=slots)
        log(f'Inventory priority resolved: {exc.free_slots} -> {slots} free slots; refresh quest journal')
