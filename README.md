# WotLKBuddy

A Python bot that quests and levels a character in World of Warcraft: Wrath of the Lich King 3.3.5a (build 12340). It is experimental and intended for authorized private-server testing.

Status: active development, pre-alpha. The live test character is an Undead Mage. Current development version: 0.61.0.

## Mission

Level a character from 1 to 80, maximizing XP per hour through questing.

The current scheduler ranks quests by level, progress and geography. Measured XP/hour optimization and a complete unattended 1–80 run remain development goals.

## Activity priorities

Combat and recovery interrupt other activities. Training, maintenance and quest discovery are scheduled between objectives and turn-ins.

| Priority | Activity | Behavior |
| --- | --- | --- |
| 0 | Session control | Character and process verification, telemetry, foreground checks, operator stop. |
| 1 | Combat | Defend against attackers, control additional mobs, use emergency consumables. |
| 2 | Corpse recovery | Ghost navigation, resurrection and resource recovery. |
| 3 | Readiness | Restore health, mana, conjured supplies and buffs. |
| 4 | Inventory | Loot kills, equip upgrades and free bag space. |
| 5 | Character development | Train spells and First Aid, allocate talents, craft bandages. |
| 6 | Maintenance | Sell surplus loot, repair equipment and restock potions. |
| 7 | Quest discovery | Accept local, chained, missed and item-start quests. |
| 8 | Turn-ins | Claim rewards and batch nearby objectives. |
| 9 | Objectives | Kill, collect and interact; defer obstructed objectives. |
| 10 | Travel | Route between questing areas and services. |

### Quest selection

- Retain the current profile while relevant quests remain in the journal; supplement XML profiles with realm data.
- Prioritize ready turn-ins, retaining the destination across delivery time slices.
- Defer a receiver at least 350 yards away for an eligible objective within 120 yards when there are fewer than 23 active quests, fewer than four pending rewards and more than two free bag slots.
- Rank eligible objectives by zone, quest level (ascending), completion percentage (descending), distance and profile order.
- Reconsider deferred quests after cooldown expiry, changed conditions or improved character capability.

## Capabilities

| Area | Implementation |
| --- | --- |
| Quest intelligence | XML profiles, realm quest relations, prerequisites, objectives, spawn and loot sources, live journal and completion history. |
| Questing | NPC and object offers, item-start and chain quests, kill objectives, mob-drop and game-object collection, NPC turn-ins and reward selection. Limited quest-vendor item acquisition. |
| Navigation | Live XYZ, Detour navmesh, continuous movement, anticipatory turns, floor/height checks, obstacle detours, entrance staging, optional MAP/MMAP/VMAP collision data and firing-position planning. |
| Travel | Segmented long-distance routes, Undercity elevator, Hearthstone binding and shortcuts. Flight network, taxi telemetry and guarded ride executor exist; automatic flight scheduling is pending. |
| Combat | Mage spell and action-bar verification; Frostbolt, Fireball, Fire Blast, Frost Nova and Polymorph; healer-first tactics, pack assessment and exact-GUID targeting. |
| Recovery | Food and water, emergency potions, controlled-combat bandaging, corpse recovery and temporary geographic death backoff. |
| Character development | Talent allocation, spell training, First Aid, bandage crafting, gear and bag upgrades. |
| Economy | Loot sales, quest-item and supply retention, repairs, training budgets, potion procurement from level 10. |
| Memory | Per-character session state, training and offer records, short-lived route and quest checkpoints. |
| Observability | RGB telemetry, goal/action/priority HUD, distance estimates, timestamped logs and decision diagnostics. |
| Testing | Offline simulators, Python regression tests, Lua checks and GitHub Actions. |

See [Capabilities and decision policy](docs/CAPABILITIES.md) for individual features, implementation status and source references.

The new bandage and potion routines require further live validation. Game-object reward turn-ins are experimental and disabled by default. Live support currently targets Undead Mages; general scripted quests and unattended full-range leveling remain incomplete.

## Supported environment

- Windows for the live client. Python 3.11 or newer (3.12 recommended).
- WoW 3.3.5a build 12340 with the included WotLKBuddyTelemetry addon.
- A live Undead Mage. The current Horde progression workflow is validated only on that character. Class-independent combat pieces exist, but the orchestration is still Mage-specific.
- External Horde XML questing profiles, compatible creature spawn data, an x86 Navigation.dll, and its matching mmaps for world navigation.
- A separate 32-bit Python install for the native navigation worker. The main controller can run on 64-bit Python.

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

External binaries and terrain assets are not bundled; the DLL architecture and navmesh format must match.

## Live usage

Start WoW, log in with your test character, and check telemetry before enabling movement:

```powershell
py -3.12 -m wotlkbuddy live-status --countdown 5
```

Continuous progression runs a read-only data preflight before the countdown. It resolves the active spawn database and reports every required missing or malformed realm export, navigation dependency, and optional enhancement. Add `--check-data` to the command below (and omit `--enable-input`) to audit without interacting with WoW. See [startup data checks](docs/DATA_PREFLIGHT.md).

Attended continuous Horde progression example (adjust the local paths):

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

Switch to WoW during the countdown. Verify the interaction binding and spell bar. Run supervised sessions; Escape or Ctrl+C stops the controller.

Run `py -3.12 -m wotlkbuddy horde-progress --help` for the current options. The individual progression modes are quests, objectives, collect, objects, turnin, gear, train, vendor, and recover.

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

Offline simulation and tests also run on Linux and macOS with Python 3.11+.

## Development priorities

1. Validate First Aid during controlled combat, emergency potion buying and use, and the recent recovery changes, in attended live runs.
2. Add deliberate tactical retreat and safe re-engagement for fights that cannot be won.
3. Wire automatic flightmaster visits and unlocking, plus verified taxi travel, into normal quest scheduling.
4. Improve getting to quest objects, re-checking patrols, recovering from encounters on the elevator approach, and fighting multiple enemies.
5. Keep useful danger and route observations between sessions, and learn real drop rates and the actual time cost of objectives and travel.
6. Measure sustainable quest XP per hour and use the measurements to choose activities and zones better.
7. Support more scripted quest mechanics, more zones, and more classes, then validate a complete level 1–80 run.

Out of scope for leveling right now: Alchemy, Herbalism, Auction House automation, other gathering professions, dungeons, raids, and PvP.

## Repository workflow

`main` is the only development branch. Branch from current main for fixes and features, add regression tests, review and merge the pull request, then delete the branch. Automatic branch deletion after merge is on. Tag validated milestones instead of keeping old feature branches around.

## Documentation

- [Capabilities and decision policy](docs/CAPABILITIES.md): current behavior in detail, priority rules, and known gaps.
- [Improvement roadmap](docs/improvement-roadmap.md): what exists, what is in progress, and what is planned.
- [Engineering baseline](docs/ENGINEERING_BASELINE.md): code-size rules and refactoring order.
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

The versioned documents keep historical implementation detail. Their limitations and examples may not match the current main branch.

## Acknowledgments and scope

Based on ideas and profiles from CopilotBuddy. Intended for authorized private-server testing.
