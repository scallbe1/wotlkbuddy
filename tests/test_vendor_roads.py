from types import SimpleNamespace as NS

from wotlkbuddy.questing import vendor_roads

WALLACE_SPOT = NS(entry=3534)
EDWIN_SPOT = NS(entry=2140)
WALLACE = (WALLACE_SPOT, 'Wallace the Blind', ())
EDWIN = (EDWIN_SPOT, 'Edwin Harly', ())


def gated(tmp_path, level='28'):
    path = tmp_path / 'roads.tsv'
    path.write_text(f'3534\tWallace the Blind\t{level}\ttest\n')
    vendor_roads._CACHE.pop(str(path), None)
    return path


def test_the_shipped_road_policy_parses_and_is_in_range():
    gates = vendor_roads.gates()
    assert gates[3534] == vendor_roads.NEVER  # user: too far, unsafe at questing levels
    assert all(1 <= level <= 80 or level == vendor_roads.NEVER for level in gates.values())


def test_a_never_road_is_dropped_even_as_the_only_offer(tmp_path):
    notes = []
    path = gated(tmp_path, 'never')
    assert vendor_roads.open_only((WALLACE,), level=80, log=notes.append, path=path) == []
    assert vendor_roads.open_first((WALLACE, EDWIN), level=80, path=path) == (EDWIN,)
    assert any('never walked to' in note for note in notes)


def test_a_held_road_yields_to_an_open_one_without_losing_the_vendor(tmp_path):
    notes = []
    ordered = vendor_roads.open_first((WALLACE, EDWIN), level=16, log=notes.append, path=gated(tmp_path))
    assert ordered == (EDWIN, WALLACE)
    assert any('Vendor road held until level 28: Wallace the Blind' in note
               for note in notes)


def test_the_recorded_level_opens_the_road_without_a_word(tmp_path):
    notes = []
    assert vendor_roads.open_first((WALLACE, EDWIN), level=28, log=notes.append, path=gated(tmp_path)) == \
        (WALLACE, EDWIN)
    assert notes == []


def test_an_empty_reserve_still_walks_the_only_held_road(tmp_path):
    # Demotion, not deletion: a mage with no healing potions takes the hard road
    # rather than none, so a held vendor is never the reason he goes without.
    notes = []
    assert vendor_roads.open_first((WALLACE,), level=16, log=notes.append, path=gated(tmp_path)) == (WALLACE,)
    assert any('walking the best offer anyway' in note for note in notes)


def test_a_vendor_with_no_recorded_road_is_never_held():
    assert vendor_roads.held_for_level(2140, 1) is None
    assert vendor_roads.held_for_level(3534, 18) == vendor_roads.NEVER
    assert vendor_roads.held_for_level(3534, 80) == vendor_roads.NEVER
