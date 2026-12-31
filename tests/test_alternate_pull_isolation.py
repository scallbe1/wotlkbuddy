"""The name or Tab selects another one than planned: who comes with it is for the fight check to say."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.threat_scan import acquire_corridor_target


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


def test_the_one_the_client_picks_is_taken_on_to_the_fight_check():
    """Live 20261231-010731: two spiders three yards apart. The other one of the two was refused 71 times."""
    (state, guid, entry), sent = _acquire((BEAR, *APPRENTICES))
    assert (guid, entry) == ('bear', 1797) and not sent
