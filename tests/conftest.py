import pytest


@pytest.fixture(autouse=True)
def _forget_empty_potion_shelves():
    """Empty-shelf memory lives for the whole process; tests start clean."""
    from wotlkbuddy.questing import potion_procurement
    potion_procurement._EMPTY_SHELVES.clear()
    yield
    potion_procurement._EMPTY_SHELVES.clear()


@pytest.fixture(autouse=True)
def _own_quest_history(tmp_path, monkeypatch):
    """No test reads or writes the operator's record of finished quests."""
    from wotlkbuddy.live import quest_history
    from wotlkbuddy.questing.training_goals import goal_path
    monkeypatch.setattr(quest_history, 'history_path',
                        lambda key, root=None: goal_path(*key, root or tmp_path/'finished-quests'))
    monkeypatch.setattr(quest_history, '_known', {})
    monkeypatch.setattr(quest_history, '_last', (None, None))


@pytest.fixture(autouse=True)
def _no_leveling_plan():
    """The plan in use is remembered for the whole process."""
    from wotlkbuddy.questing import leveling_plan
    leveling_plan._active[0] = None
    yield
    leveling_plan._active[0] = None


@pytest.fixture(autouse=True)
def _forget_the_blizzard_button():
    """Which button Blizzard is on is remembered for the whole process."""
    from wotlkbuddy.combat.blizzard import BAR_SLOT
    BAR_SLOT.clear()


@pytest.fixture(autouse=True)
def _forget_his_standings():
    """What the client said about his reputation is remembered for the whole process."""
    from wotlkbuddy.live import standings
    from wotlkbuddy.navigation.crowd_model import hostile_template
    if standings.known():
        standings.forget()
        hostile_template.cache_clear()


@pytest.fixture(autouse=True)
def _a_fresh_lookout():
    from wotlkbuddy.live.lookout import LOOKOUT
    LOOKOUT.__init__()
