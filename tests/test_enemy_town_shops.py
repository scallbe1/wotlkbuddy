"""Live 20261223: potions from Southshore cost the Undead Mage three deaths to its guards."""
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.potion_catalog import load_catalog
from wotlkbuddy.questing.vendor_roads import enemies_at, held_for_level, not_among_enemies

CATALOG = Path(__file__).parents[1]/'datadb/PotionVendors.local.tsv'
NANDAR = Vec3(-818.23, -563.16, 16.49)
HARLY = Vec3(549.58, 1602.99, 128.57)


def undead(level=22):
    return NS(player=NS(level=level), resources=NS(race_token='SCOURGE'))


def test_the_realm_says_which_potion_sellers_are_alliance():
    from wotlkbuddy.questing.gear_procurement import hostile_filter
    serves = hostile_filter(undead())
    if serves is None:
        pytest.skip('no faction data here')
    sellers = {r.name: serves(r.faction) for r in load_catalog(CATALOG)}
    assert not sellers['Nandar Branson'] and not sellers['Deneb Walker']
    assert sellers['Edwin Harly'] and sellers['Selina Weston'] and sellers["Bro'kin"]


def test_a_catalog_without_factions_still_loads(tmp_path):
    path = tmp_path/'PotionVendors.local.tsv'
    path.write_text('entry\tname\titem\trequired_level\tprice\tstock\n2140\tEdwin Harly\t858\t3\t100\t3\n')
    assert load_catalog(path)[0].faction == 0


def test_no_shop_beside_guards_he_cannot_beat():
    if enemies_at(undead(), 0) is None or not enemies_at(undead(), 0)(NANDAR):
        pytest.skip('no faction data here')
    said = []
    options = [(NS(entry=2380, position=NANDAR), 'Nandar Branson', ()),
               (NS(entry=2140, position=HARLY), 'Edwin Harly', ())]
    assert [o[1] for o in not_among_enemies(options, state=undead(), map_id=0, log=said.append)] == ['Edwin Harly']
    assert 'Nandar Branson skipped' in said[0]


def test_brokins_road_waits_for_the_level_of_alterac():
    assert held_for_level(2480, 22) == 34 and held_for_level(2480, 34) is None


def test_a_walking_vendor_is_met_away_from_the_enemy_town(monkeypatch):
    from wotlkbuddy.questing import npc_visit, vendor_roads
    monkeypatch.setattr(vendor_roads, 'enemies_at', lambda state, map_id: lambda p: p.x < -630)
    met = {}
    monkeypatch.setattr(npc_visit, 'run_patrol_with_status', lambda driver, name, acquire: acquire())
    import wotlkbuddy.questing.npc_patrol as npc_patrol
    monkeypatch.setattr(npc_patrol, 'visit_patrolling_npc', lambda **k: met.update(k))
    route = (Vec3(-339, -708, 57), Vec3(-600, -600, 30), Vec3(-660, -560, 26))
    call = dict(npc_name='Zixil', npc_id=3537, pid=1, capture=Mock(), driver=NS(awareness=object()),
                nav=NS(), world=NS(map_id=0), owner='me', dest=route[0], sleep=None, now=None,
                world_position=None, travel=None, log=lambda _: None)
    npc_visit.visit_known_patrol(spawns=NS(patrol=lambda *a: route), **call)
    assert met['points'] == route[:2]
    with pytest.raises(npc_visit.NpcTargetUnavailable):
        npc_visit.visit_known_patrol(spawns=NS(patrol=lambda *a: route[2:]), **call)
