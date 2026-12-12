import pytest


@pytest.fixture(autouse=True)
def _forget_empty_potion_shelves():
    """Empty-shelf memory lives for the whole process; tests start clean."""
    from wotlkbuddy.questing import potion_procurement
    potion_procurement._EMPTY_SHELVES.clear()
    yield
    potion_procurement._EMPTY_SHELVES.clear()
