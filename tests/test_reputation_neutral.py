"""Live 20261212-042019: The Bulwark's elite Argent Defenders became elite
patrol exclusions, and Tras could not reach the flight master 39y away."""
from pathlib import Path
import pytest
from wotlkbuddy.live.faction_catalog import FactionCatalog

ARCHIVE = Path(__file__).resolve().parents[1]/'datadb'/'realm-source'/'dbc.tar.gz'


@pytest.fixture(scope='module')
def catalog():
    if not ARCHIVE.is_file():
        pytest.skip('realm DBC archive not present')
    return FactionCatalog.load(ARCHIVE)


def template_of(catalog, faction):
    return next(t.id for t in catalog.templates.values() if t.faction == faction)


def test_argent_dawn_is_not_a_threat_to_an_undead_mage(catalog):
    assert catalog.route_relation(template_of(catalog, 529), race='Scourge') == 'unknown'
    assert catalog.reputation_only(template_of(catalog, 529), race='Scourge')


def test_factions_that_start_hostile_still_count(catalog):
    for faction in (576, 87, 70):  # Timbermaw, Bloodsail, Syndicate
        assert not catalog.reputation_only(template_of(catalog, faction), race='Scourge')


def test_unknown_race_is_not_assumed_safe(catalog):
    assert not catalog.reputation_only(template_of(catalog, 529), race='')


@pytest.mark.parametrize('town', [121, 475, 637, 854])     # Booty Bay, Gadgetzan, Ratchet, Everlook
def test_the_guards_of_a_neutral_town_do_not_keep_him_out(catalog, town):
    """Live 20261228-005350: he stood 45 yards before Ratchet because of its level 57 bruiser."""
    for race in ('Scourge', 'Human'):
        assert catalog.route_relation(town, race=race) == 'unknown'       # still no target
        assert catalog.reputation_only(town, race=race)


def test_a_town_guard_is_not_remembered_as_an_elite_patrol(catalog, monkeypatch):
    from types import SimpleNamespace as NS
    from wotlkbuddy.game.types import Vec3
    from wotlkbuddy.live import faction_catalog
    from wotlkbuddy.live.world_position import NearbyCreature
    from wotlkbuddy.questing.elite_avoidance import observe_dangerous_patrols
    monkeypatch.setattr(faction_catalog, 'realm_factions', lambda: catalog)
    state = NS(player=NS(level=27, max_health=642, guid='me'), resources=NS(race_token='Scourge'))
    where = NS(position=Vec3(-976., -3538., 41.), map_id=1)
    found = lambda entry, faction: observe_dangerous_patrols(NS(), state, where, [
        NearbyCreature('g', entry, Vec3(-983., -3582., 36.), 5000, faction, level=57)])
    assert not found(3502, 637) and found(99999, 14)
