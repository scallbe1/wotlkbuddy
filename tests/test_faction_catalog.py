import struct
from dataclasses import replace

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import faction_catalog as fc
from wotlkbuddy.live.world_position import NearbyCreature, creature_relation
from test_object_awareness import setup


def write_dbc(path, rows, fields):
    data = b''.join(struct.pack(f'<{fields}I', *r) for r in rows)
    path.write_bytes(struct.pack('<4s4I', b'WDBC', len(rows), fields,
                                 fields*4, 1)+data+b'\0')


def template(id, faction, group=0, friends=0, enemies=0, *,
             flags=0, explicit_enemy=0, explicit_friend=0):
    return (id, faction, flags, group, friends, enemies,
            explicit_enemy, 0, 0, 0, explicit_friend, 0, 0, 0)


def faction(id, reputation=-1):
    return (id, reputation & 0xffffffff, *([0]*55))


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    rows = [
        template(5, 5, 5, 4, 2),
        template(1, 1, 3, 2, 4),
        template(1215, 729, 4, 4, 2, explicit_enemy=730),
        template(9001, 42, 8, 0, 1),
        template(9002, 43, 8, 0, 0),
        template(9003, 44, 0, 0, 0),
        template(9004, 45, 0, 0, 0, explicit_enemy=5),
        template(9005, 46, 0, 0, 1, explicit_friend=5),
        template(9006, 47, 0, 0, 0, flags=0x2000),
        template(9007, 48, 4, 4, 2),
        template(9008, 999, 0, 0, 0),
    ]
    write_dbc(tmp_path/'FactionTemplate.dbc', rows, 14)
    write_dbc(tmp_path/'Faction.dbc', [faction(i, 3 if i in (44,729) else -1)
                                       for i in (1,5,42,43,44,45,46,47,48,729)], 57)
    monkeypatch.setenv('WOTLKBUDDY_DBC_DIR', str(tmp_path))
    fc.realm_factions.cache_clear()
    yield fc.realm_factions()
    fc.realm_factions.cache_clear()


def test_realm_relationships(catalog):
    assert catalog is not None
    assert catalog.route_relation(1215, 5) == 'friendly'
    assert catalog.route_relation(1215, 1) == 'hostile'
    assert catalog.route_relation(9001, 5) == 'hostile'
    assert catalog.route_relation(9002, 5) == 'neutral'
    assert catalog.route_relation(9003, 5) == 'unknown'
    assert catalog.route_relation(9004, 5) == 'hostile'
    assert catalog.route_relation(9005, 5) == 'friendly'
    assert catalog.route_relation(9006, 5) == 'unknown'
    assert catalog.route_relation(9007, 5) == 'friendly'
    assert catalog.route_relation(9008, 5) == 'unknown'
    assert catalog.route_relation(99999, 5) == 'unknown'
    assert catalog.route_relation(1215, 99999, 'Scourge') == 'unknown'
    assert catalog.route_relation(1215, race='Scourge') == 'friendly'
    assert catalog.route_relation(1215) == 'unknown'


def test_shared_awareness_uses_new_factions_without_allowlist(catalog):
    rows = (
        NearbyCreature('0xF130003B02054620', 15106, Vec3(10,0,0), 100, 1215, 55, 5),
        NearbyCreature('0xF130003B0205461A', 15106, Vec3(11,0,0), 100, 9007, 55, 5),
        NearbyCreature('0xF13000079500058F', 1941, Vec3(20,0,0), 100, 9001, 8, 5),
    )
    state, commands, awareness, where, _ = setup(rows)
    _, enemies, unknown = awareness.survey(state[0], where, probe=False)
    assert [e.guid for e in enemies] == [rows[2].guid]
    assert not unknown and not commands
    assert creature_relation(rows[1], race_token='Scourge') == 'friendly'


def test_live_hostility_overrides_dbc_friendliness(catalog):
    row = NearbyCreature('0xF130003B02054620',15106,Vec3(10,0,0),100,1215,55,5)
    state, commands, awareness, where, _ = setup((row,))
    s = state[0]
    state[0] = replace(s, player=replace(s.player, target_guid=row.guid,
                                         target_name='Frostwolf Emissary'),
                       combat_target=replace(s.combat_target, entry_id=row.entry,
                                             health=100, reaction=2,
                                             attackable=True, dead=False))
    _, enemies, unknown = awareness.survey(state[0], where)
    assert [e.guid for e in enemies] == [row.guid]
    assert not unknown and not commands


def test_missing_and_malformed_data_fall_back(tmp_path, monkeypatch):
    monkeypatch.setenv('WOTLKBUDDY_DBC_DIR', str(tmp_path))
    fc.realm_factions.cache_clear()
    try:
        assert fc.realm_factions() is None
        fc.realm_factions.cache_clear()
        (tmp_path/'FactionTemplate.dbc').write_bytes(b'bad')
        assert fc.realm_factions() is None
        with pytest.raises(ValueError, match='truncated'):
            fc.FactionCatalog.load(tmp_path)
    finally:
        fc.realm_factions.cache_clear()
