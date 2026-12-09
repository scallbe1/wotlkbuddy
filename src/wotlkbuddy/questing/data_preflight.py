"""Read-only startup checks for the full continuous progression data set."""
from dataclasses import dataclass
import csv
import os
from pathlib import Path
import sqlite3
import tarfile
from xml.etree import ElementTree

from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, resolve_creature_spawns


@dataclass(frozen=True)
class DataCheck:
    label: str
    path: Path
    required: bool
    detail: str
    ok: bool


def check(label, path, validator, *, required=True):
    try:
        detail = validator(path)
        return DataCheck(label, path, required, str(detail), True)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError,
            sqlite3.Error, tarfile.TarError, ElementTree.ParseError, EOFError) as exc:
        return DataCheck(label, path, required, str(exc), False)


def nonempty_file(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError('missing or empty file')
    return 'present'


def nonempty(value):
    if not value:
        raise ValueError('empty catalog')
    return f'{len(value)} records'


def spawn_database(path):
    with CreatureSpawnDatabase(path) as db:
        if not db._conn.execute('SELECT 1 FROM spawns LIMIT 1').fetchone():
            raise ValueError('empty spawns table')
    return 'readable SQLite spawn table'


def trainer_catalog(path):
    from wotlkbuddy.questing.trainer_eligibility import trainer_levels
    from types import SimpleNamespace
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.DictReader(stream, delimiter='\t')
        if set(rows.fieldnames or ()) != {'entry', 'spell', 'required_level'}:
            raise ValueError('unexpected trainer columns')
        for row in rows:
            if int(row['spell']) <= 0:
                raise ValueError('invalid trainer spell ID')
    return nonempty(trainer_levels(SimpleNamespace(path=path.parent/'CreatureSpawns.db')))


def flight_catalog(path):
    from wotlkbuddy.questing.flightmasters import flightmaster_rows
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = csv.DictReader(stream, delimiter='\t')
        if set(rows.fieldnames or ()) != {'entry', 'name', 'npcflag'}:
            raise ValueError('unexpected flightmaster columns')
        return nonempty(flightmaster_rows(rows))


def taxi_catalog(path):
    from wotlkbuddy.navigation.taxi_network import TaxiNetwork
    network = TaxiNetwork.load(path)
    if not network.nodes or not network.edges:
        raise ValueError('no usable taxi routes')
    return f'{len(network.nodes)} nodes, {len(network.edges)} routes'


def mmaps_directory(path):
    if not path.is_dir() or not any(p.is_file() and p.stat().st_size
                                    for p in path.glob('*.mmtile')):
        raise ValueError('missing directory or no nonempty MMAP tiles')
    return 'MMAP tiles present (regional coverage not verified)'


def profile_loader(path):
    nonempty_file(path)
    ElementTree.parse(path)
    return 'readable XML loader'


def data_catalogs(directory):
    from wotlkbuddy.questing.quest_metadata import read_quest_metadata
    from wotlkbuddy.questing.quest_requirements import read_quest_requirements
    from wotlkbuddy.questing.quest_relations import read_quest_relations
    from wotlkbuddy.questing.potion_catalog import load_catalog
    sources = (
        ('Quest eligibility', 'QuestMetadata.local.tsv',
         lambda p: nonempty(read_quest_metadata(p))),
        ('Quest objectives', 'QuestObjectives.local.tsv',
         lambda p: nonempty(read_quest_requirements(p))),
        ('Quest givers and receivers', 'QuestRelations.local.tsv',
         lambda p: nonempty(read_quest_relations(p).rows)),
        ('Mage trainer eligibility', 'MageTrainerSpells.local.tsv', trainer_catalog),
        ('Flightmaster discovery', 'Flightmasters.local.tsv', flight_catalog),
        ('Taxi network', 'realm-source/dbc.tar.gz', taxi_catalog),
        ('Potion suppliers', 'PotionVendors.local.tsv', lambda p: nonempty(load_catalog(p))),
    )
    return [check(label, directory/name, validate) for label, name, validate in sources]


def optional_catalogs(directory):
    from wotlkbuddy.questing.realm_object_spawns import load_points
    from wotlkbuddy.live.faction_catalog import FactionCatalog
    from wotlkbuddy.navigation.realm_vmap import default_vmap_atlas
    faction_dir = Path(os.environ.get('WOTLKBUDDY_DBC_DIR') or
                       Path.home()/'CopilotBuddy'/'datadb').expanduser()
    shipped = sorted((directory/'realm-source').glob('*-collision-geography.tar.gz'))
    collision = Path(os.environ.get('WOTLKBUDDY_COLLISION_ARCHIVE') or
                     (shipped[0] if shipped else
                      directory/'realm-source'/'collision-geography.tar.gz')).expanduser()
    def object_points(p):
        stat = p.stat()
        return nonempty(load_points(p, stat.st_mtime_ns, stat.st_size))
    def faction(p):
        return nonempty(FactionCatalog.load(p).templates)
    def geometry(_path):
        if default_vmap_atlas() is None:
            raise ValueError('static collision disabled or archive unavailable')
        return 'configured atlas found (regional coverage not verified)'
    def patrol_geometry(_path):
        from wotlkbuddy.questing.realm_patrols import read_geometry, ALWAYS_AVOID
        geometry, source = read_geometry(directory, ALWAYS_AVOID)
        if not geometry:
            raise ValueError('no exported avoid-entry patrol or realm spawn geometry')
        return f'{sum(map(len,geometry.values()))} patrol/spawn samples from {source.name}'
    return [
        check('Elite patrol geography', directory, patrol_geometry, required=False),
        check('Quest object spawn hints', directory/'QuestObjectSpawns.realm.tsv',
              object_points, required=False),
        check('Faction relationship hints', faction_dir, faction, required=False),
        check('Static collision hints', collision, geometry, required=False),
    ]


def collect_checks(args):
    from wotlkbuddy.questing.worlddata import repository_spawn_path
    explicit = getattr(args, 'spawns_db', None)
    fallback = Path(explicit).expanduser() if explicit else repository_spawn_path()
    try:
        spawn_path = resolve_creature_spawns(explicit)
        spawn = check('Creature spawns', spawn_path, spawn_database)
    except (OSError, ValueError, RuntimeError) as exc:
        spawn_path = fallback.resolve()
        spawn = DataCheck('Creature spawns', spawn_path, True, str(exc), False)
    directory = spawn_path.parent
    profiles = Path(args.profiles_root or Path.home()/'Questing-profiles').expanduser()
    dll = Path(args.nav_dll).expanduser() if args.nav_dll else None
    python = Path(args.python32).expanduser() if args.python32 else None
    missing = lambda flag: DataCheck(flag, Path('.'), True, 'argument not supplied', False)
    checks = [spawn, check('Quest profile loader', profiles/'Auto-Loader.xml', profile_loader)]
    checks.append(check('Navigation DLL', dll, nonempty_file) if dll else missing('--nav-dll'))
    if dll:
        checks.append(check('Navigation MMAPs', dll.parent/'mmaps', mmaps_directory))
    checks.append(check('32-bit Python executable', python, nonempty_file)
                  if python else missing('--python32'))
    return spawn_path, checks + data_catalogs(directory) + optional_catalogs(directory)


def preflight(args, log):
    """Report every dependency before gameplay; reject incomplete full-mode data."""
    spawn_path, checks = collect_checks(args)
    log(f'Data preflight: active data directory {spawn_path.parent}')
    for item in checks:
        status = 'OK' if item.ok else 'FAIL' if item.required else 'WARN'
        log(f'  [{status}] {item.label}: {item.path} — {item.detail}')
    failures = sum(item.required and not item.ok for item in checks)
    warnings = sum(not item.required and not item.ok for item in checks)
    log(f'Data preflight: {failures} required failures, {warnings} optional warnings')
    if failures:
        raise ValueError('Data preflight failed; correct all FAIL entries before enabling input')
    args.spawns_db = str(spawn_path)
