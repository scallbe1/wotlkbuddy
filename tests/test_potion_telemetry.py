import pytest

from wotlkbuddy.live.potion_telemetry import parse_potion_rows


def test_ready_and_cooling_stacks_and_live_stock():
    rows=['PH\t1\t1\t1\t3','PB\t0\t4\t929\t2\t12\t0',
          'PB\t1\t5\t2455\t1\t5\t1','PV\t4\t858\t50\t-1\t3\t1']
    obs=parse_potion_rows(rows)
    assert obs.bag_complete and obs.shop_complete and obs.uses_mana
    assert obs.stacks[0].quantity==2 and not obs.stacks[0].ready
    assert obs.stacks[1].ready and obs.offers[0].stock==-1
    with pytest.raises(ValueError,match='Incomplete'):
        parse_potion_rows(rows[:-1])
    with pytest.raises(ValueError):
        parse_potion_rows(rows+[rows[1]])


def test_empty_inventory_is_distinct_from_incomplete():
    assert parse_potion_rows(['PH\t1\t0\t0\t0']).bag_complete
    assert not parse_potion_rows(['PH\t0\t0\t0\t0']).bag_complete
