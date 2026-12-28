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
def _forget_the_blizzard_button():
    """Which button Blizzard is on is remembered for the whole process."""
    from wotlkbuddy.combat.blizzard import BAR_SLOT
    BAR_SLOT.clear()
