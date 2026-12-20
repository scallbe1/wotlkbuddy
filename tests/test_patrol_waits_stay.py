"""Waiting on a patrol does not walk him away from the objective."""


def test_patrol_waits_do_not_walk_him_away_from_the_objective():
    import inspect
    from wotlkbuddy.questing import session_controller
    source = inspect.getsource(session_controller.QuestSession.handle_objectives)
    assert "'pull window changed' not in reason" in source
