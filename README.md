# WotLKBuddy

A Python bot that quests and levels a character in World of Warcraft: Wrath of the Lich King 3.3.5a (build 12340). It is experimental and intended for authorized private-server testing.

Status: active development, pre-alpha. The live test character is an Undead Mage. Current development version: 0.1.0

## Mission

Level a character from 1 to 80, maximizing XP per hour through questing.

The current scheduler ranks quests by level, progress and geography. Measured XP/hour optimization and a complete unattended 1–80 run remain development goals.

Indoor objective approaches retain the tracked XYZ without repeatedly selecting targets on
another floor. Guard scans use the configured ranged budget and the connected mesh
ahead; exact-GUID camera acquisition can vary both pitch and yaw without steering
the character. A confirmed Frost Nova permits bounded measured retreat pulses,
including a fresh flank check after an actual backpedal collision. Bandaging still
requires verified separation and uninterrupted recovery.

When a connected descent reaches a measured ramp position with a small altitude
offset, the entrance model refreshes its route instead of recording a wall.
If no further stage exists, an exact in-range objective can receive a bounded
normal encounter assessment, or a short verified local approach can establish
a firing position. Camera pitch adjustment never steers the character.

Post-combat mana readiness is adaptive: two verified enemies raise the recovery
target to 90%, three or more to 95%; every two subsequent confirmed solo fights
reduce the reserve one tier until the normal 60% travel policy returns.
This per-character in-session observation survives phase changes.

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

### Priority activities

Session control gates everything; the other activities act only while it
holds. Descriptions below are shipped behavior. Two routines (in-combat
bandaging and potion buying) are integrated but still awaiting live
validation, and the flight pieces exist without automatic scheduling.

**0. Session control.** Verify the client process, character identity,
telemetry freshness and foreground state before any action. Untrusted
observations fail closed. Escape or Ctrl+C stops at the next phase boundary;
recoverable failures are supervised and deferred instead of ending the run.

**1. Combat.** A verified attacker interrupts everything else. Pack
assessment weighs creature level, health, proximity, own resources, terrain
and each mob's role (healer or damage-dealer, from compiled realm data), and
skips unsafe pulls. Fighting uses exact-GUID targeting, a Frostbolt opening
and slow, Fireball filler, Fire Blast to execute, Polymorph on escorts with
priority on healers and casters, and Frost Nova plus a short verified retreat
when crowded; the retreat step takes a measured flank around a wall when
straight back is blocked (test-verified, awaiting live runs). Emergency
potions and bandages apply only under strict combat
conditions and await live validation; deliberate tactical retreat is not yet
built.

**2. Corpse recovery.** Release spirit, locate the corpse from verified
coordinates, navigate to a reachable location within the 39-yard 3D reclaim
radius (including safe ground above or below the corpse), and reclaim only after
live readiness and local creature checks. A repeat death in the same area defers the
responsible objectives or receivers for the rest of the session.

**3. Readiness.** Eat and drink out of combat on safer ground, maintain
conjured food and water from verified inventory counts, and restore Frost
Armor and Arcane Intellect.

**4. Inventory.** Loot quest and defensive corpses from the confirmed corpse;
defer when bags are full. Equip larger bags and Mage gear under the verified
stat, quality and level policy, and recover free bag space before reward
pickups or new pulls.

**5. Character development.** Spend talent points on the Mage build policy,
train useful spell ranks when a trainer and coin allow (unaffordable ranks
are remembered and retried), and keep First Aid current: craft the best
learned bandage tier, keep a stack on hand, protect useful cloth and sell
verified excess.

**6. Maintenance.** Sell surplus loot while protecting quest items, supplies,
relevant equipment, the Hearthstone and cloth; repair at the durability
threshold; keep three usable potions from level 10, refilling below two.
Potion buying is integrated and awaiting live validation.

**7. Quest discovery.** Accept verified NPC offers, chained follow-ups and
item-start quests, interact with object quest givers, and pick up reachable
missed quests that server history shows as uncompleted. Catch-up sweeps use
bounded travel legs with the usual identity, cooldown and threat guards.

**8. Turn-ins.** Verify the receiver, dialog, chosen reward and the journal
record before completing anything, and batch nearby reward trips. A chosen
delivery destination stays pinned through long journeys. Game-object reward
turn-ins are experimental and opt-in.

**9. Objectives.** Kill, collect and interact with the exact required source:
the creature entries, catalog-backed creature or object fallbacks (only when
unambiguous) and the loaded game objects, with journal credit as the only
proof of completion. Nearby ordinary interruptions trigger a short guarded
local observation and fresh route/encounter plan, not a distant quest trip.
Long capability/elite cooldowns and repeated-death safety gates remain.
On connected crypt or cave routes, clear guards along short verified legs
before assessing the required target, even when the target is near in XYZ.
Checkpoints preserve measured geometry, not stale encounter cooldowns.

**10. Travel.** Route across the navmesh in segmented legs with live
re-anchoring and obstacle recovery, ride the Undercity elevator, and use the
Hearthstone after comparing walking cost. Flightmaster candidates, taxi
telemetry and a guarded ride executor are implemented; automatic flight
scheduling is pending.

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
| Combat | Mage spell and action-bar verification; Frostbolt, Fireball, Fire Blast, Frost Nova and Polymorph; healer-first tactics, pack assessment with mob roles from compiled realm data, and exact-GUID targeting. |
| Recovery | Food and water, emergency potions, controlled-combat bandaging, corpse recovery and temporary geographic death backoff. |
| Character development | Talent allocation, spell training, First Aid, bandage crafting, gear and bag upgrades. |
| Economy | Loot sales, quest-item and supply retention, repairs, training budgets, potion procurement from level 10. |
| Memory | Per-character session state, training and offer records, short-lived route and quest checkpoints. |
| Observability | RGB telemetry, goal/action/priority HUD, distance estimates, a log in plain words in `logs/`, and every measurement behind it in `logs/details/` under the same name. |
| Testing | Offline simulators, Python regression tests, Lua checks and GitHub Actions. |

See [Capabilities and decision policy](docs/CAPABILITIES.md) for individual features, implementation status and source references.

The new bandage and potion routines require further live validation. Game-object reward turn-ins are experimental and disabled by default. Live support currently targets Mages and has been validated on an Undead Mage; Alliance characters are accepted but untested; general scripted quests and unattended full-range leveling remain incomplete.

### Recorded navigation corridors

The bundled `questing/corridors/0/silverpine-safe-contour.xml` contains the operator-recorded Silverpine passage. Live quest-camp travel prefers its contiguous XYZ waypoints when both endpoints are within 25 yards of the passage, in either direction. Every leg must pass native mesh clearance and current static/live patrol exclusions; unrelated or rejected routes fall back to normal Detour planning. Recorded passages use close waypoint tracking without unverified shortcuts or local recovery replans. The recording is evidence of prior traversal, not a guarantee against mobile elites. Live validation is pending.

## Supported environment

- Windows for the live client. Python 3.11 or newer (3.12 recommended).
- WoW 3.3.5a build 12340 with the included WotLKBuddyTelemetry addon.
- A live Mage of either faction. The faction comes from the character's race: profiles, flight paths and profile conditions follow it. Progression has been validated only on an Undead Mage; Alliance travel such as boats and the Deeprun Tram is not modelled yet. Class-independent combat pieces exist, but the orchestration is still Mage-specific.
- External Horde or Alliance XML questing profiles, compatible creature spawn data, an x86 Navigation.dll, and its matching mmaps for world navigation.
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

After that `run --only continuous` updates itself: it pulls the newest `main` at the start and again between two tasks, copies a changed addon into WoW and puts WoW in front. `--no-update` turns that off.

For native navigation, install the package in your 32-bit Python environment as well:

```powershell
& "$HOME\Python312-32\python.exe" -m pip install -e .
```

Obtain compatible assets separately:

- [CopilotBuddy](https://github.com/Likon69/CopilotBuddy): compatible creature spawn data and reference implementation.
- An x86 Navigation.dll and its matching mmaps directory.

External binaries and terrain assets are not bundled; the DLL architecture and navmesh format must match.
The Horde and Alliance quest profiles are: a copy of [Questing-profiles](https://github.com/Likon69/Questing-profiles)
lives in `src/wotlkbuddy/questing_profiles` and is the default `--profiles-root`.

## Live usage

Start WoW, log in with your test character, and check telemetry before enabling movement:

```powershell
py -3.12 -m wotlkbuddy live-status --countdown 5
```

Continuous progression runs a read-only data preflight before the countdown. It resolves the active spawn database and reports every required missing or malformed realm export, navigation dependency, and optional enhancement. Add `--check-data` to the command below (and omit `--enable-input`) to audit without interacting with WoW. See [startup data checks](docs/DATA_PREFLIGHT.md).

Attended continuous progression example (adjust the local paths):

```powershell
py -3.12 -m wotlkbuddy run `
  --only continuous `
  --nav-dll "$HOME\CopilotNav\Navigation.dll" `
  --python32 "$HOME\Python312-32\python.exe" `
  --interact-key f `
  --scan-yards 35 `
  --auto-minutes 180 `
  --enable-input `
  --countdown 5
```

Run from your clone of this repository. Without `--spawns-db`, the bot uses `datadb/` in the repo for the spawn database and every realm export next to it; see [local setup](docs/LOCAL_SETUP.md) for what lives outside the repo.

Switch to WoW during the countdown. Verify the interaction binding and spell bar. Run supervised sessions; Escape or Ctrl+C stops the controller.

Run `py -3.12 -m wotlkbuddy run --help` for the current options. The individual progression modes are quests, objectives, collect, objects, turnin, gear, train, vendor, and recover.

## Architecture

```text
addons/WotLKBuddyTelemetry/   In-game Lua telemetry and HUD
src/wotlkbuddy/
  cli.py                     Commands and progression orchestration
  combat/                    Combat runtime, spell/rotation components
  questing/                  Questing, combat, recovery and NPC services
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

1. Validate First Aid bandaging, emergency potion buying and use, and the recent recovery changes in attended live runs.
2. Add deliberate tactical retreat and safe re-engagement for fights that cannot be won.
3. Wire automatic flightmaster visits and unlocking, plus verified taxi travel, into normal quest scheduling.
4. Extend quest discovery and objective handling beyond profiles: resolve missing givers and sources from the server catalog, synthesize executable objectives, and report unsupported scripted behavior explicitly instead of inventing work.
5. Keep useful danger and route observations between sessions, and use that evidence for jump recovery and blocked approaches.
6. Measure sustainable quest XP per hour — including real drop rates and the actual time cost of objectives and travel — and use the measurements to choose activities and zones better.
7. Support scripted and escort quest mechanics, more zones and more classes, then validate a complete level 1–80 run.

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
