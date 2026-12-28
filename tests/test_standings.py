"""The operator, 20261227: read his real standing with a faction, not the one his race starts with."""
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live import faction_catalog, standings
from wotlkbuddy.live.faction_catalog import FactionCatalog
from wotlkbuddy.live.world_map_catalog import default_dbc_source
from wotlkbuddy.live.world_position import NearbyCreature, passive_creature
from wotlkbuddy.live.standings import note, parse_row, with_standings

RATCHET, UNDERCITY, TIMBERMAW, STORMWIND_GUARD = 637, 68, 414, 11


@pytest.fixture(scope='module')
def catalog():
    if not default_dbc_source().is_file():
        pytest.skip('realm DBC archive not present')
    return FactionCatalog.load(default_dbc_source())


@pytest.mark.parametrize('value,relation,safe', [(2, 'hostile', False), (3, 'neutral', True),
                                                 (4, 'neutral', True), (6, 'friendly', True)])
def test_ratchet_goes_by_what_he_did_there(monkeypatch, catalog, value, relation, safe):
    note('me', 'Ratchet', value)
    assert catalog.route_relation(RATCHET, race='Scourge') == relation
    camp = NearbyCreature('g', 3502, Vec3(0, 0, 0), 5000, RATCHET, level=57)
    monkeypatch.setattr(faction_catalog, 'realm_factions', lambda: catalog)
    assert passive_creature(camp, race_token='Scourge') is safe


def test_a_faction_that_starts_hostile_can_be_won_over(catalog):
    assert catalog.route_relation(TIMBERMAW, race='Scourge') == 'hostile'
    note('me', 'Timbermaw Hold', 3)
    assert catalog.route_relation(TIMBERMAW, race='Scourge') == 'neutral'


def test_his_own_side_and_the_enemy_stay_what_they_are(catalog):
    note('me', 'Undercity', 4)
    note('me', 'Stormwind', 1)
    assert catalog.route_relation(UNDERCITY, race='Scourge') == 'friendly'
    assert catalog.route_relation(STORMWIND_GUARD, race='Scourge') == 'hostile'


def test_the_row_is_read_and_another_character_starts_afresh():
    seen = []
    decode = with_standings(lambda data, sequence: seen.append(data) or NS(player=NS(guid=sequence)))
    decode(b'A\t1\nRS\tBooty Bay\t2\nZ\t1\n', 'one')
    assert seen == [b'A\t1\nZ\t1\n'] and standings.standing('Booty Bay') == 2
    decode(b'RS\t\t9\n', 'one')
    assert standings.known() == {'Booty Bay': 2}
    decode(b'RS\tRatchet                         \t4\n', 'two')
    assert standings.known() == {'Ratchet': 4}
    assert parse_row('RS\tRatchet\tx') is None and parse_row('RS\tRatchet') is None


@pytest.mark.skipif(shutil.which('lua5.1') is None, reason='no Lua 5.1')
def test_lua_sends_one_faction_after_another():
    source = (Path(__file__).resolve().parents[1]/'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua').read_text()
    block = source.split('-- BEGIN FACTION STANDINGS\n')[1].split('-- END FACTION STANDINGS')[0]
    script = '''local clock = 0
GetTime = function() clock = clock + 1 return clock end
local function safe(value) return tostring(value) end
local rows = {{'Horde', 4, true, false}, {'Undercity', 5}, {'Steamwheedle Cartel', 4, true, true}, {'Ratchet', 4}}
GetNumFactions = function() return #rows end
GetFactionInfo = function(i) local r = rows[i]
    return r[1], '', r[2], 0, 3000, 500, nil, true, r[3], nil, r[4] end
'''+block+'''
for _ = 1, 4 do print(tostring((standingRow()))) end
rows = {{'Horde', 4, true, false}}
print(tostring((standingRow())))
rows = {}
print(tostring((standingRow())))
'''
    out = subprocess.run(['lua5.1', '-'], input=script, capture_output=True, text=True, check=True).stdout
    lines = out.splitlines()
    assert len({len(line) for line in lines[:4]}) == 1          # or the whole grid shakes
    assert [line.replace('  ', '').replace(' \t', '\t') for line in lines] == ['RS\tUndercity\t5', 'RS\tSteamwheedle Cartel\t4', 'RS\tRatchet\t4',
                                'RS\tUndercity\t5', 'nil', 'nil']
