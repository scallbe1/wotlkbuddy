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


from wotlkbuddy.live.codec import parse_payload, TelemetryError
from wotlkbuddy.live.potion_telemetry import with_potion_status

PLAYER=b'P\tAarr\t0x000000000000025F\t4\t60\t60\t0\t0\t0.4\t0.6\t2\t12\tDeathknell\t\t\n'


@pytest.mark.parametrize('rows', [
    b'PH\t1\t0\t1\t1\nPB\t0\t4\t858\t2\t3\n',
    b'PB\t0\t4\t858\t2\t3\t1\n',
    b'PH\t1\t0\t1\t2\nPB\t0\t4\t858\t2\t3\t1\n',
    b'PH\t1\t0\t1\t1\nPB\t0\t4\t858\t2\t3\tbad\n',
])
def test_invalid_optional_potion_block_does_not_break_player_telemetry(rows):
    state=parse_payload(PLAYER+rows,1)
    assert state.player.name=='Aarr'
    assert not state.potion_inventory.bag_complete
    assert not state.potion_inventory.shop_complete
    assert state.potion_inventory.stacks==()
    assert state.potion_inventory.offers==()


def test_core_validation_is_not_relaxed():
    with pytest.raises(TelemetryError):
        parse_payload(b'PH\t1\t0\t1\t1\nPB\t0\t4\t858\n',1)


def test_valid_observation_still_recovers_on_next_frame():
    state=parse_payload(PLAYER+b'PH\t1\t0\t1\t1\nPB\t0\t4\t858\t2\t3\t1\n',2)
    assert state.potion_inventory.bag_complete
    assert state.potion_inventory.stacks[0].ready


def test_rejected_extension_diagnostic_is_bounded(monkeypatch):
    from wotlkbuddy.live.potion_telemetry import PotionObservation
    from dataclasses import dataclass
    from wotlkbuddy.live import potion_telemetry as module
    @dataclass
    class Core:
        potion_inventory: object = None
    warnings=[]
    monkeypatch.setattr(module,'report_invalid_potions',lambda reason,sample:warnings.append((reason,sample)))
    decoder=with_potion_status(lambda data,sequence:Core())
    for i in range(3):
        state=decoder(b'PB\t0\t4\t858\n',i)
        assert state.potion_inventory==PotionObservation(False,False,False,(),())
    assert len(warnings)==1
    assert 'header seen=False' in warnings[0][0]
