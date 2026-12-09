"""Faction tables come from the repo's realm DBC archive, not a separate folder."""
from wotlkbuddy.live import faction_catalog
from wotlkbuddy.live.world_map_catalog import default_dbc_source


def test_default_source_is_the_repo_archive(monkeypatch):
    monkeypatch.delenv('WOTLKBUDDY_DBC_DIR', raising=False)
    assert faction_catalog.faction_source() == default_dbc_source()


def test_override_still_wins(monkeypatch, tmp_path):
    monkeypatch.setenv('WOTLKBUDDY_DBC_DIR', str(tmp_path))
    assert faction_catalog.faction_source() == tmp_path


def test_catalog_loads_from_the_archive():
    catalog = faction_catalog.FactionCatalog.load(default_dbc_source())
    assert len(catalog.templates) > 800 and len(catalog.factions) > 300
    assert catalog.player(None, 'Human') is not None
    assert catalog.player(None, 'Undead') is not None
