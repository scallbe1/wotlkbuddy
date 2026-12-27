"""Live 20261224-180421, Durnholde Keep: a Shadow Mage nobody had noticed killed him, twice."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.combat import crowd_control as cc, mage_tactics
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing import patrol_hold
from wotlkbuddy.questing.encounter import Enemy

WATCHMAN, MAGE = 2261, 2244


def mob(guid, entry, x, on_him, level=21, health=500):
    return Enemy(guid, entry, guid, Vec3(x, 0, 0), level, 'normal', health, on_him=on_him)


def fight(*enemies, linked=None):
    state = NS(player=NS(guid='me', target_guid='watchman', in_combat=True, dead=False, health=208,
                         max_health=412, level=23),
               combat_target=NS(entry_id=WATCHMAN), target_auras=('Frost Nova',))
    driver = NS(combat_position=lambda _: NS(position=Vec3(0, 0, 0), map_id=0), linked_fight=linked,
                awareness=NS(survey=lambda s, where, probe=False: (s, enemies, ())))
    return state, driver


def test_the_one_shooting_from_afar_is_known_and_named():
    logs = []
    state, driver = fight(mob('watchman', WATCHMAN, 3, True), mob('mage', MAGE, 18, True), mob('idle', WATCHMAN, 9, False))
    assert [e.guid for e in cc.others_on_him(state, driver, logs.append)] == ['mage']
    assert logs == ['On him now: watchman L21 3y, mage L21 18y (casts)']
    cc.others_on_him(state, driver, logs.append)
    assert len(logs) == 1                       # said once, until it changes


def test_the_sheep_and_the_unread_are_not_counted():
    held = cc.LinkedFight(mob('watchman', WATCHMAN, 3, True), mob('mage', MAGE, 18, True), None, 99.)
    state, driver = fight(mob('watchman', WATCHMAN, 3, True), mob('mage', MAGE, 18, True), linked=held)
    assert cc.others_on_him(state, driver) == ()
    state, driver = fight(mob('watchman', WATCHMAN, 3, True), mob('mage', MAGE, 18, None))
    assert cc.others_on_him(state, driver) == ()


def test_the_second_attacker_comes_before_nova_and_its_steps_back(monkeypatch):
    order = []
    monkeypatch.setattr(mage_tactics, 'reactive_control', lambda s, **_: order.append('sheep') or s)
    monkeypatch.setattr(mage_tactics, 'frost_kite', lambda s, **_: order.append('nova') or s)
    state, driver = fight(mob('watchman', WATCHMAN, 3, True), mob('mage', MAGE, 18, True))
    mage_tactics.reactive_control_and_kite(state, driver=driver, fresh=None, log=lambda _: None)
    assert order == ['sheep', 'nova']           # his target is frozen: this used to end right here
    order.clear()
    state, driver = fight(mob('watchman', WATCHMAN, 3, True), mob('mage', MAGE, 18, False))
    mage_tactics.reactive_control_and_kite(state, driver=driver, fresh=None, log=lambda _: None)
    assert order == ['nova']


@pytest.mark.parametrize('distance,moves', [(18, True), (30, False)])
def test_he_does_not_wait_for_a_pull_where_they_can_see_him(distance, moves):
    here = {'x': 0.}
    state = NS(player=NS(level=23, in_combat=False))
    driver = NS(combat_position=lambda _: NS(position=Vec3(here['x'], 0, 0)))

    def back(s):
        assert driver._withdrawing_to_rest
        here['x'] = -20.
        return s
    driver.withdraw_before_rest = back
    logs = []
    out = patrol_hold.wait_out_of_reach(state, (mob('mage', MAGE, distance, False, level=22),), Vec3(0, 0, 0),
                                        None, driver, logs.append)
    assert (out is state) is moves and bool(logs) is moves
    assert not getattr(driver, '_withdrawing_to_rest', False)


def test_the_target_of_each_creature_is_read_from_the_client():
    from test_live_world_position import GUID, FakeMemory
    from wotlkbuddy.live import world_position as wp
    memory, creatures = FakeMemory(), {0xF130 << 48 | MAGE << 24 | 1: GUID, 0xF130 << 48 | WATCHMAN << 24 | 2: 0}
    last = memory.player
    fields = 0x700000
    memory.u32(memory.player + 8, 0)
    for i, (guid, target) in enumerate(creatures.items()):
        at, desc = 0x500000 + i*0x10000, fields + i*0x1000
        memory.u32(last + wp.NEXT_OBJECT_OFFSET, at)
        memory.u64(at + wp.OBJECT_GUID_OFFSET, guid)
        memory.u32(at + wp.NEXT_OBJECT_OFFSET, 0)
        memory.u32(at + 8, desc)
        for j, v in enumerate((1690., 1660., 122.)):
            memory.f32(at + wp.WORLD_POSITION_OFFSET + 4*j, v)
        memory.u64(desc, guid)
        memory.u64(desc + 4*0x12, target)
        for field, value in ((0x18, 473), (0x36, 22), (0x37, 87)):
            memory.u32(desc + 4*field, value)
        last = at
    seen = wp.observe_nearby_creature_details(memory, expected_guid=f'0x{GUID:016X}', center=Vec3(1690, 1660, 122))
    assert [(m.entry, m.on_him) for m in seen] == [(MAGE, True), (WATCHMAN, False)]
    assert [m.target for m in seen] == [f'0x{GUID:016X}', '']
