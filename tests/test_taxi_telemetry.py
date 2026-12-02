import pytest
from wotlkbuddy.live.taxi_telemetry import parse_taxi_rows


def test_taxi_map_readiness_and_flight_state():
    rows=['TX\t0\t1\t3','TN\t1\tCURRENT\t-1\tHere',
          'TN\t2\tREACHABLE\t110\tThere','TN\t3\tNONE\t-1\tUnknown']
    view=parse_taxi_rows(rows)
    assert view.complete and view.rows[1].cost==110
    assert not view.riding
    assert parse_taxi_rows(['TX\t1\t0\t0']).riding
    assert not parse_taxi_rows(['TX\t0\t1\t0']).complete
    assert parse_taxi_rows(['P\tother']) is None
    with pytest.raises(ValueError,match='Incomplete'):
        parse_taxi_rows(rows[:-1])
    with pytest.raises(ValueError):
        parse_taxi_rows(rows+[rows[-1]])
