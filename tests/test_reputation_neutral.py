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
