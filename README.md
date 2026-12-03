# WotLKBuddy

A Python bot that quests and levels a character in World of Warcraft: Wrath of the Lich King 3.3.5a (build 12340). It is experimental and intended for authorized private-server testing.

Status: active development, pre-alpha. The live test character is an Undead Mage. Current development version: 0.61.0.

## Mission

Take a character from level 1 to 80 through quests, at the most XP per hour that can be sustained without repeated deaths. Combat, travel, training, gear, First Aid, and money-making all serve the questing. Prefer safe, productive questing over dying repeatedly, unnecessary trips, fights you do not need, or retrying things that are not working.

The full 1–80 run is the design goal. The bot has not yet proven it can do the whole range unattended. The live controller chooses work using quest level, completion progress, distance, and what it has observed to be feasible. It does not yet measure quest XP per hour or plan around that measurement.

## Operating doctrine

These priorities are tiers of importance, not a fixed execution order. An emergency can interrupt ordinary work at any time, and the scheduler fits service errands, nearby quest offers, and training in between quest work.

| Priority | Activity | How it decides |
| --- | --- | --- |
| 0 | Session integrity | Confirm the right character, live telemetry, game focus, and input authorization. Stop when the operator stops it. |
| 1 | Combat and survival | Deal with mobs that are actually attacking before traveling or interacting with NPCs. Uses verified crowd control, damage, emergency healing, and brief disengagements to create distance. Fully automatic retreat is still planned. |
| 2 | Death recovery | Release the corpse and walk back to it. Pick a safe moment to reclaim the body, restore resources, and re-check the area. |
| 3 | Readiness | Restore health, mana, conjured food and water, and known buffs. Do not start fights beyond current capability. |
| 4 | Loot and inventory | Loot verified kills before sitting, protect quest items, equip real upgrades, and free bag space when bags get full. |
| 5 | Character development | Learn useful spells as they become available, spend talents according to the class build, train and practice First Aid. |
| 6 | Economy and maintenance | Keep money for training, repair gear, sell surplus loot, and restock emergency supplies from cash reserves. |
| 7 | Quest discovery | Pick up eligible local, chained, and item-start quests. Recover missed offers without pointless trips back. |
| 8 | Quest turn-in | Collect completed rewards and XP. Group objectives that are near each other instead of crossing the zone over and over. |
| 9 | Quest objectives | Kill, collect from, and interact with verified targets. Put blocked objectives on hold for now and work on alternatives. |
| 10 | Relocation | Move on to the next quest area using supported profiles and routes that are actually walkable. Use transport when it is integrated and available. |

### How the bot chooses among active quests

- It stays with the current profile while its quests are still in the journal, and uses the realm's own data to fill in profile gaps.
- Ready rewards and nearby NPCs are worked first, normally. A delivery that is already in progress is carried from one planning cycle to the next when it is safe.
- A turn-in NPC 350 or more yards away can wait if there is a doable objective within 120 yards, and there is journal space, no reward waiting, and room in the bags.
- Doable objectives at known, safer hotspots come before deferred ones. Among ordinary candidates the order is: work in the current zone first, then lower known quest level, then higher completion percentage, then shorter distance to the hotspot, then profile step order.
- A temporarily blocked objective or receiver is set aside, not dropped. It comes back into consideration when conditions change, progress happens, the character gets stronger, or a cooldown expires.
- Quest completion, reward acceptance, and inventory changes need evidence from the game. Mechanics the bot cannot support are reported, not invented.

See [Capabilities and decision policy](docs/CAPABILITIES.md) for the full implementation inventory, source modules, and limitations.

## Current capabilities

"Implemented" below means the code exists in the live workflow or a named supporting component. It does not mean every case has been tested in the game. The recent changes to bandaging, potion buying, transport, and backing off from blocked locations still need live confirmation.

| Area | Current capability |
| --- | --- |
| Quest intelligence | Reads XML profiles, the live journal, and server completion history. Knows the realm's own prerequisites, quest givers and receivers, spawn and loot sources, and objective counts, runs scripted-quest diagnostics, and adds realm quests the profiles do not cover. |
| Questing | Picks up quests from eligible NPCs and objects, starts item and chain quests, recovers missed offers, works kill, mob-drop, and game-object collection objectives, and turns in to NPCs with verified rewards. Can buy quest items from specific vendors where supported. |
| Quest planning | Ranks quests by distance, level, and progress, groups objectives by geography, switches to other activities when useful, defers objectives the character cannot handle yet, and caps the length of each hunt and delivery leg. |
| Navigation | Moves using verified world coordinates over an external Detour navmesh. It walks continuously, turns corners before arriving, checks terrain and floor height, routes around obstacles and mobs, stages at entrances, can use the realm's MAP/MMAP/VMAP collision data, and picks shot positions before fighting. |
| Travel | Walks long routes in segments, handles the Undercity elevator, binds and uses a hearthstone only when verified, and takes opportunistic Hearthstone shortcuts. The flight network, its discovery cache, live taxi observations, a guarded ride executor, and route comparison all exist. Automatic flightmaster visits and flight planning across a route are not finished. |
| Combat | Checks the Mage action bar, maintains buffs, pulls with Frostbolt, damages with Fireball, finishes with Fire Blast, uses Frost Nova to create distance, sheeps extra mobs with Polymorph, has tactics for healers and packs, attacks the exact creature targeted by GUID, and takes defensive actions only when verified. |
| Recovery | Conjured food and water, rest and buff upkeep, an emergency health and mana potion policy, bandaging during controlled combat, corpse recovery, and temporary avoidance of a place where the character has died repeatedly. The new bandage and potion paths await live testing. |
| Character growth | Advances Mage talents, checks spells and ranks, manages training budgets, trains First Aid and crafts bandages, and upgrades cloth gear and bags. |
| Economy | Protects a keep list from being sold, sells loot only with verification, clears full bags after combat, uses repair services, and buys emergency potions from local realm vendors once the character is level 10 or higher. |
| Persistence | Keeps per-character session memory of training and offer records, plus a short-term checkpoint of entrances, reference points, and deferred quests. There is no permanent global danger map. |
| Observability | RGB telemetry, a HUD showing the current goal, action, and priority, distance estimates, timed logs, journal coverage, and diagnostics that explain decisions. |
| Verification | Offline simulation, regression tests, Lua integrity and syntax checks, and GitHub Actions. Attended live testing is still essential. |

Game-object reward turn-ins are experimental and off by default. Other classes, a complete unattended 1–80 run, general scripted quest mechanics, dungeons, raids, PvP, and gathering professions are not established live capabilities.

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

The external binaries and terrain data are not bundled. Make sure the DLL architecture and navmesh format match. A DLL that loads without errors is not proof its paths are correct.

## Live usage

Start WoW, log in with your test character, and check telemetry before enabling movement:

```powershell
py -3.12 -m wotlkbuddy live-status --countdown 5
```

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

Switch to the game window during the countdown. Check that the interact key and the spell action bar on the character match what you configured. Start with short supervised sessions. Press Escape or Ctrl+C to stop if the behavior looks wrong. The bot sends input only when explicitly authorized, and it checks telemetry and window focus before acting. These guards do not prevent every failure.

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

The simulator and unit tests also run on Linux and macOS with Python 3.11 or newer. The live Windows integration needs its own in-game testing. Passing unit tests does not prove live compatibility.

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

This project was informed by CopilotBuddy and its questing profiles. WotLKBuddy is a Python-first implementation, with native navigation as an optional external component. Use only trusted external assets and plugins, and use this automation only on servers that permit it.
