# What lives outside the repository

Everything WotLKBuddy needs to run should be either in this repository or
rebuildable from a public source. This page lists every file or folder the
code reads from outside the repo, what it is, and how to get it back if a
disk is lost.

## Which folder to run from

Run commands from your clone of this repository. Nothing in the code depends
on the folder name. Older milestone docs say `cd C:\Users\seanc\wotlkbuddy-v05`
only because that was the clone used during v0.5; any clone works. Run logs
are written to `logs\` inside whatever folder you start from.

Before deleting an old clone, check it has nothing unpushed:

```powershell
git status --short          # uncommitted changes
git log origin/main..HEAD   # commits not on GitHub
git status --ignored datadb # data files git is not tracking
```

## Realm exports: in the repository

These were exported from the live realm and lived only in the home machine's
clone (`wotlkbuddy-v05\datadb`) until December 2026. They are now committed
in `datadb\`, next to `CreatureSpawns.db`, which is where the bot looks for
them when `--spawns-db` is not given:

| File | Needed for | Made by |
|---|---|---|
| `MageTrainerSpells.local.tsv` | Trainer eligibility (**required**) | `tools/export_mage_trainer_spells.sql` |
| `Flightmasters.local.tsv` | Flight-path discovery (**required**) | `tools/export_flightmasters.sql` |
| `PotionVendors.local.tsv` | Potion trips (**required**) | `tools/export_potion_vendors.sql` |
| `CreaturePatrols.local.tsv` | Elite patrol avoidance | `tools/export_creature_patrols.sql` |
| `QuestObjectSpawns.realm.tsv` | Quest object spawn hints | realm export |
| `QuestCatalog.realm.xml` | Realm quest catalog | realm export |
| `realm-source\tirisfal-collision-geography.tar.gz` | Static collision (opt-in) | `tools/export_collision_geography.py` |

When you re-export one of these, copy it into the repo's `datadb\` and
commit it. `py -3.12 -m wotlkbuddy run --only continuous --check-data ...`
lists any required export that is missing.

## Large binaries: back up outside git

These are too large for a normal git repository. Keep a copy on a cloud
drive or an external disk, or attach them to a GitHub release.

| Item | Default location | Needed for | Rebuild |
|---|---|---|---|
| `Navigation.dll` + `mmaps\` | `$HOME\CopilotNav\` | All world navigation (**required**) | Came with your CopilotNav setup; back up the whole folder, since rebuilding means compiling the native Detour library and extracting mmaps from the client |
| `datadb\geography\` (maps, vmaps, mmaps, ~1.8 GB) | in the clone, ignored by git | Optional terrain and collision hints | Extract from the client; `docs/OFFLINE_COLLISION_REPLAY.md` |
| `*-collision-geography.tar.gz` | `datadb\realm-source\` | Optional static collision | `tools/export_collision_geography.py` |

## Reinstallable

| Item | Default location | Needed for | Get it back |
|---|---|---|---|
| Quest profiles | `$HOME\Questing-profiles` | Quest routes beyond the bundled ones (**required** for `run`) | `git clone https://github.com/Likon69/Questing-profiles` |
| 32-bit Python 3.12 | `$HOME\Python312-32` | The navigation worker (**required**) | python.org installer (x86), then `pip install -e .` from the clone |
| Telemetry addon in the WoW client | `<WoW>\Interface\AddOns` | Everything live | `py -3.12 -m wotlkbuddy install-addon --wow-dir "<WoW folder>"` |
| WoW 3.3.5a client | your install | Everything live | your own copy |

## Learned state: optional

`$HOME\.wotlkbuddy\` holds what the bot learned on your realm: First Aid
progress, discovered flight paths (`taxi-discovery.json`), quest-offer and
training checks. Losing it costs some re-learning, nothing more. Back it up
with the binaries if you want to skip that.

## No longer needed

`$HOME\CopilotBuddy\datadb` used to be the only source of the faction tables
(`FactionTemplate.dbc`, `Faction.dbc`). They are read from
`datadb\realm-source\dbc.tar.gz` in the repo now; `WOTLKBUDDY_DBC_DIR` still
overrides. The repo's `datadb\CreatureSpawns.db` replaces the copy there.

## Environment variables

All optional overrides: `WOTLKBUDDY_DBC_DIR`, `WOTLKBUDDY_DBC_ARCHIVE`,
`WOTLKBUDDY_GEOGRAPHY_ROOT`, `WOTLKBUDDY_COLLISION_ARCHIVE`,
`WOTLKBUDDY_STATIC_COLLISION`, `WOTLKBUDDY_OBJECT_REWARDS`, `WOTLKBUDDY_REALM`.
