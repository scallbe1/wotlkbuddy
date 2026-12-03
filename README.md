# WotLKBuddy

Python-first, experimental questing and character-progression automation for **World of Warcraft: Wrath of the Lich King 3.3.5a (build 12340)**, intended for authorized private-server testing.

**Status:** Active development / pre-alpha. The primary live test character is an Undead Mage. Current development version: **0.61.0**.

## Mission

Progress a character from **level 1 to level 80**, maximizing sustainable XP per hour through quest completion on an authorized private realm. Combat, travel, training, equipment, First Aid and economic activity are supporting means, not competing ends. Prefer productive, survivable questing over repeated deaths, avoidable journeys, unnecessary fights or idle retries.

The level 1–80 mission is the design objective, not a claim of proven full-range autonomy. The live controller currently uses quest level, completion progress, geography and observed feasibility as heuristics; it does **not** yet calculate or globally optimize measured quest XP/hour.

## Operating doctrine

These are priority tiers, not an unconditional execution order. Critical state can preempt ordinary activities; the scheduler interleaves service checks, nearby offers and training with quest work.

| Priority | Activity | Decision principle |
| --- | --- | --- |
| 0 | Session integrity | Verify character, telemetry, game focus and input authorization; honor explicit stop. |
| 1 | Active combat and survival | Resolve actual aggression before travel or NPC interaction. Use verified crowd control, damage, emergency healing and short tactical separation. General automatic retreat remains planned. |
| 2 | Death recovery | Release and navigate to the corpse; select a safe reclaim opportunity, recover resources, reassess danger. |
| 3 | Readiness | Restore health, mana, conjured supplies and learned buffs; do not initiate encounters beyond current capability. |
| 4 | Loot and inventory | Collect verified kills before resting, protect quest items, equip suitable upgrades and clear bag pressure. |
| 5 | Character development | Learn available useful spells, spend talents according to the class build, train and practice First Aid. |
| 6 | Economy and maintenance | Fund training, repair equipment, sell surplus loot and replenish emergency supplies with cash reserves. |
| 7 | Quest discovery | Accept eligible local, chained and item-start quests; recover missed supported offers without needless return trips. |
| 8 | Quest delivery | Claim completed rewards and XP; batch geographically sensible objectives rather than repeatedly crossing a zone. |
| 9 | Quest objectives | Kill, collect and interact with verified targets; defer temporarily blocked work and select alternatives. |
| 10 | Relocation | Follow supported profiles and feasible routes into subsequent quest areas. Choose economical transport when integrated and available. |

### How active quests are ranked today

- Keep the current profile when its quests remain in the live journal; use authoritative realm metadata to supplement profile coverage.
- Normally prefer ready rewards and nearby receivers. Preserve a progressing delivery across time slices when safe.
- A remote receiver (350+ yards) may be postponed for an eligible local objective (within 120 yards), if journal, pending-reward and bag limits permit.
- Prefer actionable, non-deferred objectives with safer known hotspots. Among ordinary candidates, prioritize current-zone work, lower known quest level, greater completion percentage, shorter estimated hotspot distance, then profile step order.
- Temporarily blocked objectives and receivers are deprioritized, not abandoned. Reconsider when conditions change, progress is made, capabilities improve or the cooldown expires.
- Quest completion, reward acceptance and inventory changes require live evidence. Unsupported quest mechanics are reported rather than fabricated.

See [Capabilities and decision policy](docs/CAPABILITIES.md) for the complete implementation inventory, source modules, and limitations.

## Current capabilities

**Implemented** means code exists in the live workflow or an explicitly identified supporting component. It does not mean every condition has been validated in game. Recent additions to bandaging, potion procurement, transport and geographic backoff need live confirmation.

| Area | Current capability |
| --- | --- |
| Quest intelligence | XML profiles, live journal and server completion history; local realm prerequisites, giver/receiver relations, spawn and loot sources, objective counts, scripted-quest diagnostics; supplemental realm quests. |
| Questing | Eligible NPC and object offers, item-start and chained quests, missed-offer recovery, kill objectives, mob-drop collections, game-object collection, verified NPC turn-ins and reward selection. Specific supported quest-vendor acquisition. |
| Quest planning | Locality/level/progress ranking, geographic batching, alternate activities, capability-sensitive deferrals, bounded hunt and delivery slices. |
| Navigation | Verified world XYZ, external Detour navmesh, continuous movement, anticipatory turns, terrain/floor checks, obstacle and encounter detours, entrance staging, optional realm MAP/MMAP/VMAP collision evidence and firing-position planning. |
| Travel | Segmented long walks, Undercity elevator handling, verified hearth binding and opportunistic Hearthstone shortcuts. Flight network, discovery cache, live taxi observations, guarded ride executor and route comparison exist; automatic flightmaster visits and strategic flight scheduling are incomplete. |
| Combat | Mage action-bar verification, buffs, Frostbolt pull, Fireball damage, Fire Blast execute, Frost Nova separation, Polymorph and healer/pack tactics, exact-GUID targeting and verified defensive combat. |
| Recovery | Food/water conjuration, rest and buff maintenance, emergency health/mana potion policy, controlled in-combat bandaging, corpse recovery and temporary repeated-death avoidance. New bandage/potion paths are awaiting live validation. |
| Development | Mage talent progression, spell/rank checks, training budgets, First Aid training and bandage crafting, cloth gear and bag upgrades. |
| Economy | Protected vendor inventory, verified sales, post-combat bag-pressure recovery, repair services and level-10+ emergency potion procurement from local realm vendors. |
| Persistence | Per-character session memory, training/offer records, short-lived checkpoint of entrances, anchors and quest deferrals; not a persistent global danger map. |
| Observability | RGB telemetry, goal/action and priority HUD, distance estimates, timed logs, journal coverage and decision diagnostics. |
| Verification | Offline simulation, regression tests, Lua integrity/syntax and GitHub Actions; attended live tests remain essential. |

Experimental game-object reward turn-ins are disabled by default. Other classes, full unattended 1–80 progression, generalized scripted quests, dungeons, raids, PvP and gathering professions are not established live capabilities.

## Supported environment

- Windows for live client integration; Python 3.11+ (Python 3.12 recommended).
- WoW 3.3.5a build 12340, with the included WotLKBuddyTelemetry addon.
- A living Undead Mage for the current live Horde progression workflow. Other classes are not yet validated; class-independent combat components exist, but Mage-specific orchestration remains.
- External Horde XML questing profiles, compatible creature spawn data, x86 Navigation.dll and matching mmaps for world navigation.
- A separate 32-bit Python installation for the native navigation worker. The main controller can use 64-bit Python.

## Installation

From PowerShell:

```powershell
git clone https://github.com/scallbe1/wotlkbuddy.git
cd wotlkbuddy
py -3.12 -m pip install -e ".[live,dev]"
py -3.12 -m wotlkbuddy install-addon --wow-dir "C:\Games\WoW 3.3.5a"
```

Replace the game directory with your actual installation path. Enable the addon in WoW and use `/reload` after installing or updating it.

For native navigation, install the package in your 32-bit Python environment as well:

```powershell
& "$HOME\Python312-32\python.exe" -m pip install -e .
```

Obtain compatible assets separately:

- [Questing-profiles](https://github.com/Likon69/Questing-profiles): Horde XML profiles.
- [CopilotBuddy](https://github.com/Likon69/CopilotBuddy): compatible creature spawn data and reference implementation.
- An x86 Navigation.dll and its matching mmaps directory.

The external binaries and terrain assets are not bundled. Match the DLL architecture and navmesh format; successfully loading a DLL alone does not validate its paths.

## Live usage

Start WoW, log in to your test character, and verify telemetry before enabling movement:

```powershell
py -3.12 -m wotlkbuddy live-status --countdown 5
```

Continuous, attended Horde progression example (adjust local paths):

```powershell
py -3.12 -m wotlkbuddy horde-progress `
  --only continuous `
  --profiles-root "$HOME\Questing-profiles" `
  --nav-dll "$HOME\CopilotNav\Navigation.dll" `
  --python32 "$HOME\Python312-32\python.exe" `
  --spawns-db "$HOME\CopilotBuddy\datadb\CreatureSpawns.db" `
  --interact-key f `
  --scan-yards 35 `
  --max-cycles 80 `
  --auto-minutes 180 `
  --enable-input `
  --countdown 5
```

Switch to the game during the countdown. Verify the configured interaction binding and existing spell action bar. Begin with short, supervised sessions; stop with Escape or Ctrl+C if behavior is unexpected. Input requires explicit authorization and the controller uses telemetry and foreground checks. Do not assume these guards prevent every failure.

Use `py -3.12 -m wotlkbuddy horde-progress --help` for current options. Individual progression modes include quests, objectives, collect, objects, turnin, gear, train, vendor and recover.

## Architecture

```text
addons/WotLKBuddyTelemetry/   In-game Lua telemetry and HUD
src/wotlkbuddy/
  cli.py                     Commands and progression orchestration
  combat/                    Combat runtime, spell/rotation components
  horde/                     Questing, combat, recovery and NPC services
  live/                      Telemetry capture, world state and movement
  navigation/                Native Detour adapter and 32-bit worker IPC
  profiles/                  XML profile parsers
  game/                      Game interfaces, simulation and Win32 primitives
  engine/                    Behavior trees and lifecycle
  bots/                      Offline grind and quest bots
  ui/                        Optional desktop simulator
tests/                       Automated regression tests
docs/                        Feature-specific guides and historical milestones
```

## Offline development and testing

```powershell
py -3.12 -m pip install -e ".[dev]"
py -3.12 -m pytest -q
py -3.12 -m wotlkbuddy simulate --ticks 20
py -3.12 -m wotlkbuddy quest-simulate --ticks 100
```

The simulator and unit tests can also run on Linux/macOS with Python 3.11+. Live Windows integration requires separate in-game validation. Passing unit tests does not establish live compatibility.

## Development priorities

1. Validate controlled-combat First Aid, emergency potion purchasing/use and recent recovery changes in attended live runs.
2. Implement deliberate tactical retreat and safe re-engagement when combat becomes unwinnable.
3. Integrate automatic flightmaster visits/unlocking and verified taxi travel into ordinary quest scheduling.
4. Improve tactical access to quest objects, patrol reassessment, elevator approach encounter recovery and multi-enemy combat.
5. Persist useful geographic danger/route observations across sessions; learn actual drop rates and objective/travel costs.
6. Measure sustainable quest XP/hour and use the measurements to improve activity and zone selection.
7. Expand supported scripted quest mechanics, zones and class runtimes, then validate complete level 1–80 progression.

Alchemy, Herbalism, Auction House automation, other gathering professions, dungeons, raids and PvP are outside the current leveling scope.

## Repository workflow

`main` is the single authoritative development branch. Create short-lived branches from current main for fixes and features, add regression tests, review and merge pull requests, then delete the source branch. Automatic branch deletion after merge is enabled. Use release tags for validated milestones rather than keeping obsolete feature branches.

## Documentation

- [Capabilities and decision policy](docs/CAPABILITIES.md) — detailed current behavior, priority rules and gaps
- [Improvement roadmap](docs/improvement-roadmap.md) — what exists, what is in progress, what is planned
- [Engineering baseline](docs/ENGINEERING_BASELINE.md) — code-size rules and refactoring order
- [Live client setup](docs/LIVE_CLIENT.md)
- [Quest simulator and profile execution](docs/QUESTBOT.md)
- [Quest reference data](docs/quest-reference.md) and [quest item loot sources](docs/quest-loot-reference.md)
- [Server quest discovery](docs/server-quest-discovery.md) and [server spawn database](docs/server-spawn-database.md)
- [Profile-driven NPC services](docs/PROFILE_DRIVEN_NPC_SERVICES_V022.md)
- [Navigation and world coordinates](docs/HORDE_NAVIGATION_V014.md)
- [Active objectives and HUD](docs/ACTIVE_OBJECTIVES_HUD_V025.md)
- [Item collection](docs/COLLECT_ITEM_V028.md)
- [Vendor and bag recovery](docs/VENDOR_BAG_RECOVERY_V029.md)
- [Game-object quests](docs/GAMEOBJECT_QUESTS_V032.md)

The versioned documents preserve historical implementation details; their limitations and examples may not describe the current main branch.

## Acknowledgments and scope

The project is informed by CopilotBuddy and its associated questing profiles. WotLKBuddy is a Python-first implementation with optional external native navigation. Use only trusted external assets and plugins, and only on servers where this automation is permitted.
