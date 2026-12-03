"""Startup data validation is independent of game telemetry or keyboard input."""
from argparse import Namespace
from pathlib import Path
import sqlite3
from unittest.mock import patch

import pytest

from wotlkbuddy.horde.data_preflight import (
    DataCheck, check, flight_catalog, nonempty_file, preflight, spawn_database,
    trainer_catalog, collect_checks,
)


def test_missing_and_empty_file(tmp_path):
    path = tmp_path/'export.tsv'
    assert not check('export', path, nonempty_file).ok
    path.touch()
    assert not check('export', path, nonempty_file).ok
    path.write_text('content')
    assert check('export', path, nonempty_file).ok


def test_spawn_schema(tmp_path):
    path = tmp_path/'CreatureSpawns.db'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE spawns(entry, map_id, x, y, z)')
        assert not check('spawns', path, spawn_database).ok
        db.execute('INSERT INTO spawns VALUES (1, 0, 1, 2, 3)')
    assert check('spawns', path, spawn_database).ok


def test_header_only_and_valid_exports(tmp_path):
    trainer = tmp_path/'MageTrainerSpells.local.tsv'
    trainer.write_text('entry\tspell\trequired_level\n')
    assert not check('trainer', trainer, trainer_catalog).ok
    trainer.write_text('entry\tspell\trequired_level\n1\t2\t4\n')
    assert check('trainer', trainer, trainer_catalog).ok
    flight = tmp_path/'Flightmasters.local.tsv'
    flight.write_text('entry\tname\tnpcflag\n')
    assert not check('flight', flight, flight_catalog).ok
    flight.write_text('entry\tname\tnpcflag\n1\tTest\t8192\n')
    assert check('flight', flight, flight_catalog).ok


def test_reports_all_failures_and_optional_warning(tmp_path):
    path = tmp_path/'CreatureSpawns.db'
    checks = [DataCheck('missing one', path, True, 'missing', False),
              DataCheck('missing two', path, True, 'missing', False),
              DataCheck('optional', path, False, 'missing', False)]
    messages = []
    with patch('wotlkbuddy.horde.data_preflight.collect_checks',
               return_value=(path, checks)), pytest.raises(ValueError):
        preflight(Namespace(), messages.append)
    assert sum('[FAIL]' in line for line in messages) == 2
    assert any('[WARN]' in line for line in messages)


def test_explicit_spawn_directory_and_optional_warning(tmp_path):
    path = tmp_path/'CreatureSpawns.db'
    args = Namespace(spawns_db=str(path), profiles_root=None, nav_dll=None, python32=None)
    resolved, checks = collect_checks(args)
    assert resolved == path
    assert any(item.path == tmp_path/'Flightmasters.local.tsv' and not item.ok
               for item in checks)
    with patch('wotlkbuddy.horde.data_preflight.collect_checks',
               return_value=(path, [DataCheck('optional', path, False, 'missing', False)])):
        preflight(args, lambda _: None)
    assert args.spawns_db == str(path)


def test_cli_does_not_launch_on_preflight_failure():
    from wotlkbuddy import cli
    args = Namespace(func=cli._horde_progress, only='continuous')
    with patch('wotlkbuddy.horde.data_preflight.preflight', side_effect=ValueError('missing')):
        assert cli.execute_cli_command(args) == 1


def test_cli_check_only_does_not_launch():
    from wotlkbuddy import cli
    args = Namespace(only='continuous', check_data=True)
    with patch.object(cli, '_horde_progress') as progress, \
         patch('wotlkbuddy.horde.data_preflight.preflight') as audit:
        args.func = progress
        assert cli.execute_cli_command(args) == 0
        audit.assert_called_once()
        progress.assert_not_called()
