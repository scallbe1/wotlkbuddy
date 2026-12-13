"""Food and water are not used while swimming (live 20261213-060405)."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat.mage_supplies import swimming
from wotlkbuddy.live.swim_telemetry import with_swim_status


def test_swim_row_is_decoded_and_removed_before_the_core_decoder():
    seen = {}
    def core(data, sequence):
        seen['data'] = data
        from wotlkbuddy.live.codec import ClientTelemetry
        return ClientTelemetry.__new__(ClientTelemetry)
    import dataclasses
    from wotlkbuddy.live import swim_telemetry
    original = swim_telemetry.replace
    swim_telemetry.replace = lambda obj, **kw: NS(**kw)
    try:
        out = with_swim_status(core)(b'P\tx\nSW\t1\n', 1)
    finally:
        swim_telemetry.replace = original
    assert out.swimming is True and b'SW' not in seen['data']
    assert dataclasses


def test_a_bad_swim_row_is_rejected():
    from wotlkbuddy.live.codec import TelemetryError
    with pytest.raises(TelemetryError):
        with_swim_status(lambda d, s: None)(b'SW\t2\n', 1)


def test_no_food_or_drink_while_swimming():
    logs = []
    assert swimming(NS(swimming=True), logs.append) and 'Swimming' in logs[0]
    assert not swimming(NS(swimming=False), logs.append)
    assert not swimming(NS(), logs.append)   # older addon: unknown, carry on
