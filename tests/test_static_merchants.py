from types import SimpleNamespace as NS

from wotlkbuddy.questing.merchant import static_merchants


def test_an_optional_sale_skips_a_patrolling_vendor():
    morley = NS(entry=4571, name='Morley Bates', position=(0, 0, 0))
    still = NS(entry=4572, name='Steady Vendor', position=(5, 0, 0))
    spawns = NS(patrol=lambda entry, map_id, pos: ((1, 2),) if entry == 4571 else ())
    logs = []
    assert static_merchants((morley, still), spawns, 0, logs.append) == (still,)
    assert any('Morley Bates' in m for m in logs)
    assert static_merchants((morley,), NS(), 0, logs.append) == (morley,)
