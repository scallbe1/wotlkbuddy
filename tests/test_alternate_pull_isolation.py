"""Tab fell on a bear standing with two apprentices; the 'alternate' pull
brought all three. An alternate target must be alone."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.threat_scan import acquire_corridor_target, alternate_company


def mob(guid, entry, x, y):
    return NS(guid=guid, entry=entry, position=Vec3(x, y, 0))


BEAR = mob('bear', 1797, 0, 0)
APPRENTICES = (mob('a1', 1867, 8, 6), mob('a2', 1867, -5, 12))


def _acquire(enemies):
    state = NS(player=NS(target_guid='bear', in_combat=False), combat_target=NS(entry_id=1797))
    awareness = NS(acquire=lambda s, guid, entry: state)
    sent = []
    driver = NS(chat=sent.append)
    out = acquire_corridor_target(state, 'a1', 1867, awareness=awareness,
                                  candidates=[(25, 'a1', 1867), (30, 'bear', 1797)],
                                  driver=driver, fresh=lambda s: s, max_targets=4, pack_positions=[],
                                  log=lambda m: None, remember_failure=False, enemies=enemies)
    return out, sent


def test_an_alternate_standing_with_others_is_not_pulled():
    assert alternate_company('bear', (BEAR, *APPRENTICES)) == 2
    with pytest.raises(LiveControlError):
        _acquire((BEAR, *APPRENTICES))


def test_an_isolated_alternate_is_still_used():
    far = (mob('a1', 1867, 60, 0), mob('a2', 1867, 70, 10))
    (state, guid, entry), sent = _acquire((BEAR, *far))
    assert (guid, entry) == ('bear', 1797) and not sent
