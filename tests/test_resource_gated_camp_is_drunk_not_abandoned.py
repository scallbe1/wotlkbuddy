from types import SimpleNamespace as NS

from wotlkbuddy.questing import hunt_session, quest_batching, recovery_rest
from wotlkbuddy.live.control import TaskInterrupted

REFUSAL = 'Unsafe encounter: resource-gated corridor pack; recover and re-approach same objective'


def telemetry(mana, monkeypatch, *, restores_mana):
    calls = {'rest': 0}
    state = NS(player=NS(health=347, max_health=347), resources=NS(mana=mana, max_mana=850))

    def round_of_supplies(current, rounds, **kwargs):
        if restores_mana:
            kwargs['capture']().resources.mana = 850
        return current, rounds + 1, True

    monkeypatch.setattr(recovery_rest, 'round_of_supplies', round_of_supplies)
    return NS(driver=NS(), capture=lambda: state, log=lambda *_: None,
              rest=lambda current, full=False: (calls.__setitem__('rest', calls['rest'] + 1),
                                                current)[1]), calls


def recover(telemetry):
    hunt_session.wire_hunt_navigation(telemetry, NS(), pid=1, nav=None,
        world_position=lambda state: (1, NS(map_id=0)), travel=None)
    return telemetry.driver.recover_corridor_resources(NS())


def test_a_camp_that_only_blocked_mana_is_recovered_by_drinking(monkeypatch):
    live, calls = telemetry(477, monkeypatch, restores_mana=True)
    recover(live)
    assert calls['rest'] == 0


def test_a_camp_that_supplies_cannot_fix_still_rests(monkeypatch):
    live, calls = telemetry(477, monkeypatch, restores_mana=False)
    recover(live)
    assert calls['rest'] == 1


def test_a_resource_gated_refusal_does_not_park_the_reward():
    assert quest_batching.receiver_route_is_blocked(RuntimeError(REFUSAL)) is False


def test_a_route_that_really_is_blocked_still_parks_the_reward():
    assert quest_batching.receiver_route_is_blocked(TaskInterrupted('no route'))
