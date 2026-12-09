"""Existing CLI entry points delegate to independently importable services."""
from wotlkbuddy import cli
from wotlkbuddy.questing.session_recovery import recover_death


def test_cli_delegates_to_application_services():
    assert cli._recover_death is recover_death
