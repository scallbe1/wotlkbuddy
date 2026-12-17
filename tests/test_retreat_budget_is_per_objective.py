"""Retreats are paid for by the objective, not by each attempt at it.

Live Arlan 20261217-020620: 'Changing approach: retreating 58.7y along a
verified route' four times outside one house door while working Maggot Eye.
A hunt creates its route state once and allows two retreats, so each new
attempt at the same camp arrived with a fresh allowance and gave the ground
away again.
"""
from types import SimpleNamespace as NS

from wotlkbuddy.questing import hunt_retry


def test_a_second_attempt_at_the_same_objective_starts_with_the_budget_spent():
    driver = NS()
    first = hunt_retry.share_retreat_budget(driver, hunt_retry.HuntRouteState(), 1882)
    hunt_retry.record_retreat(first)
    hunt_retry.record_retreat(first)
    assert first.retreat_ledger == {'1882': 2}
    second = hunt_retry.share_retreat_budget(driver, hunt_retry.HuntRouteState(), 1882)
    assert second.tactical_retreats == 2
    # The retreat branch is gated on tactical_retreats<2, so a retry with the
    # budget spent has no retreat candidates left.
    assert not (second.tactical_retreats < 2)


def test_another_objective_keeps_its_own_ground():
    driver = NS()
    balnir = hunt_retry.share_retreat_budget(driver, hunt_retry.HuntRouteState(), 1882)
    hunt_retry.record_retreat(balnir)
    chill = hunt_retry.share_retreat_budget(driver, hunt_retry.HuntRouteState(), 375)
    assert chill.tactical_retreats == 0
    assert balnir.retreat_ledger == {'1882': 1}


def test_a_driver_without_a_ledger_gains_one():
    driver = NS()
    routes = hunt_retry.share_retreat_budget(driver, hunt_retry.HuntRouteState(), 462)
    hunt_retry.record_retreat(routes)
    assert driver.hunt_retreats_used == {'462': 1}
