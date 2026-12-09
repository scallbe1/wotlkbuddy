"""Object/item prerequisites are data rows, not quest-specific code."""
import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import object_prerequisites as op


def test_marla_row_is_loaded_from_data():
    marla = op.prerequisite_for(6395, 178090)
    assert (marla.object_name, marla.item_id, marla.item_name, marla.item_count) == (
        "Marla's Grave", 16333, "Samuel's Remains", 1)
    assert (marla.source_entry, marla.source_name) == (1919, 'Samuel Fipps')
    assert marla.landmark.map_id == 0 and marla.landmark.entry == 1919
    assert marla.landmark.position == Vec3(1982.90, 1376.01, 63.05)


def test_other_quests_and_objects_have_no_prerequisite():
    assert op.prerequisite_for(6395, 1) is None
    assert op.prerequisite_for(1, 178090) is None
    assert op.object_name(178090) == "Marla's Grave"
    assert op.object_name(1) == ''


def test_item_in_bags_needs_the_right_item_and_count():
    marla = op.prerequisite_for(6395, 178090)
    class S:
        def __init__(self, item, count):
            self.tracked_item_id, self.tracked_item_count = item, count
    assert marla.item_in_bags(S(16333, 1))
    assert not marla.item_in_bags(S(16333, 0))
    assert not marla.item_in_bags(S(16333, None))
    assert not marla.item_in_bags(S(999, 5))


def test_rows_without_a_landmark_are_allowed():
    row = op._row(['10', '20', 'Altar', '30', 'Key', '2', '40', 'Keeper',
                   '', '', '', '', 'https://example.org/'])
    assert row.landmark is None and row.item_count == 2


@pytest.mark.parametrize('fields', [
    ['10', '20', 'Altar', '30', 'Key', '2', '40', 'Keeper', '', '', '', ''],
    ['x', '20', 'Altar', '30', 'Key', '1', '40', 'Keeper', '', '', '', '', ''],
    ['10', '20', '', '30', 'Key', '1', '40', 'Keeper', '', '', '', '', ''],
    ['10', '20', 'Altar', '30', 'Key', '0', '40', 'Keeper', '', '', '', '', ''],
    ['10', '20', 'Altar', '30', 'Key', '1', '40', 'Keeper', '0', 'nan', '1', '2', ''],
])
def test_malformed_rows_are_rejected(fields):
    with pytest.raises(ValueError):
        op._row(fields)
