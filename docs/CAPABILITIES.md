# Capabilities and decision policy

The README defines the mission: level 1–80 with sustainable quest XP/hour as the primary outcome. This document is the implementation inventory for the current Undead Mage live controller. The source and live game are authoritative; test coverage is not proof of successful live execution.

Status definitions: **Integrated** = called by ordinary supported live progression (possibly requiring local assets); **Experimental** = opt-in or awaiting live validation; **Component** = reusable code present but not yet automatically scheduled; **Planned** = not a complete implementation.

## 1. Session and action ownership

| Capability | Status | Current behavior |
| --- | --- | --- |
| Continuous progression | Integrated | Bounded cycles/time, fresh journal each phase, single activity owner. |
| Explicit stop and owner verification | Integrated | Foreground, identity, process and telemetry checks; Escape/Ctrl+C; invalid observations fail closed. |
| Combat preemption | Integrated | Active aggression interrupts travel, NPC transactions, resource upkeep and ordinary activity; settle combat before leaving a phase. |
| Supervised interruptions | Integrated | Typed recoverable failures, route wait, retry and death/aggro handling instead of treating every interruption as fatal. |
| Resume | Integrated | Reconcile journal and already-open follow-up panels; retain progressing receiver during a delivery slice. |
| Long-running unattended autonomy | Planned | Attended testing only; no claim of zero manual intervention. |

Sources: [session controller](../src/wotlkbuddy/questing/session_controller.py), [supervisor](../src/wotlkbuddy/questing/session_supervisor.py), [activity ownership](../src/wotlkbuddy/questing/session_activity.py), [CLI orchestration](../src/wotlkbuddy/cli.py).

## 2. Quest intelligence and activities

| Capability | Status | Current behavior |
| --- | --- | --- |
| Quest journal and server history | Integrated | Read active quests, progress, completion and known server history; do not reaccept completed work. |
| Profile selection | Integrated | Select Horde XML by level and journal; retain relevant profile until outstanding work clears. |
| Realm data augmentation | Integrated | Numeric quest prerequisites, giver/receiver relations, objective counts, spawn and drop sources where available; supplement executable profile gaps. |
| NPC offers | Integrated | Check local eligible offers with exact NPC and quest verification; throttle unsuccessful visits. |
| Missed offers | Integrated | Discover reachable unresolved quests and walk verified route legs; no global perfect quest coverage claim. |
| Item-start and chained quests | Integrated | Accept verified inventory starters and NPC follow-ups, including already-open detail. |
| Object quest givers | Integrated | Profile/realm-backed object interaction, exact identity and live quest offer. |
| Kill objectives | Integrated | Hunt exact required creature entries, use journal credit rather than assuming kills count. |
| Item collection | Integrated | Match required item and live journal, farm profile/catalog-supported creature sources; avoid unrelated targets. |
| Game-object objectives | Integrated | Locate exact loaded objects, stage safe approach and confirm interaction/collection. |
| Quest vendor items | Integrated (limited) | Verified single Coarse Thread acquisition for a supported early quest; not generic vendor quest handling. |
| NPC reward turn-in | Integrated | Verify receiver, dialog, selected reward and completion history; reconcile equipment. |
| Object reward turn-in | Shipped | On by default (WOTLKBUDDY_OBJECT_REWARDS=0 defers them); realm-confirmed object, coordinates, identifiable reward panel and journal completion required. Never run live before this build. |
| Scripted, escort and special mechanics | Planned | Detect/report unsupported script-controlled work; no general escort or scripted quest executor. |
| XP/hour optimization | Planned | Current rank is heuristic, not a measured reward/time optimizer. |

### Objective and delivery priorities

The [quest ranker](../src/wotlkbuddy/questing/quest_priority.py) uses measured objective locality, regional distance, lower known quest level, descending progress, estimated distance and profile order. The console lists evaluated eligible objectives, the selected quest and the first comparator field that separated each alternative. Temporary deferral and geographic death backoff are shown when applied. The [batching module](../src/wotlkbuddy/questing/quest_batching.py) usually chooses the closest eligible ready receiver and can favor local objectives over a distant reward trip, with fewer than 23 quests, fewer than four pending rewards and more than two free bag slots. Delivery pins preserve verified travel progress. Obstructions generally earn a 120-second deferral; capability-blocked encounters or death during delivery can earn 600 seconds. Resource recovery, improved capability or changed blocker evidence can reopen objective work. The [hazard module](../src/wotlkbuddy/questing/death_hazards.py) also applies session-scoped geographic backoff.

Sources: [objective orchestration](../src/wotlkbuddy/questing/session_objectives.py), [realm profile](../src/wotlkbuddy/questing/realm_profile.py), [offer discovery](../src/wotlkbuddy/questing/local_offers.py), [object reward scope](OBJECT_REWARDS.md).

## 3. Movement, routing and transportation

| Capability | Status | Current behavior |
| --- | --- | --- |
| World position | Integrated | Read verified same-character XYZ, map and facing; avoid screen-map approximations for navigation. |
| Detour route | Integrated | External native x86 Navigation.dll worker, matching mmaps, segmented paths; reject partial or incompatible floors. |
| Continuous movement | Integrated | Hold forward across suitable legs, anticipate turns, use precise corner/steep terrain adjustments. |
| Collision/obstacle recovery | Integrated | Re-anchor to live location, test local alternatives, backtrack and remember entrances/approach evidence. |
| Terrain and VMAP evidence | Integrated (optional) | Local MAP/MMAP/VMAP data via geography directory/archive, static collision opt-in; candidate paths still need native/live verification. |
| Ranged firing access | Integrated (optional geography) | Find feasible casting positions around obstacles; validate approach geometry, not a guarantee of server spell LOS. |
| Encounter avoidance | Integrated | Scan upcoming corridor, distinguish passive/hostile/inferred creatures, avoid unmanageable packs, try detours or defer. |
| Long-distance deliveries | Integrated | Bound route segments and retain original receiver through long journeys. |
| Undercity elevator | Integrated, live reliability incomplete | Board/ride/exit verification, recovery and segmented approach; not a universal transport solver. |
| Hearthstone | Integrated | Verify bind anchor and availability; compare walking cost and use suitable shortcut. |
| Flight data and node discovery | Component | Realm DBC flight network, flightmaster candidates, live taxi-frame telemetry, character/realm-scoped discovery store. |
| Flight execution | Component | Verify source, destination and fare; monitor ride and landing; no automatic booking in ordinary scheduler yet. |
| Strategic transport choice | Component | Compare walking, hearth and known same-map taxi paths using estimated costs; automatic scheduler integration pending. |

Sources: [architecture](ARCHITECTURE.md), [offline collision replay](OFFLINE_COLLISION_REPLAY.md), [flight network](FLIGHT_NETWORK.md), [flightmaster discovery](FLIGHTMASTER_DISCOVERY.md), [taxi execution](TAXI_EXECUTION.md), [strategic transport](STRATEGIC_TRANSPORT.md).

## 4. Combat and survival

| Capability | Status | Current behavior |
| --- | --- | --- |
| Spellbook/action bars | Integrated | Verify learned Mage spells and usable bound actions; preserve existing bar unless placement is explicitly enabled. |
| Buffs | Integrated | Frost Armor and Arcane Intellect when learned; recover mana after maintenance. |
| Ranged rotation | Integrated | Prefer Frostbolt opening/slow, Fireball filler, Fire Blast execute, use verified readiness and exact target. |
| Target acquisition | Integrated | Exact GUID/entry/name checks, bounded target cycling, prefer local feasible targets. |
| Defensive combat | Integrated | Engage verified active attackers, reassess after target/health changes and record kills. |
| Pack assessment | Integrated | Consider creature level, HP, proximity, player resources, roles and terrain; skip unsafe pulls. |
| Crowd control | Integrated | Polymorph eligible escorts, prioritize healer/caster threats, keep damage on uncontrolled enemies, recontrol at critical HP. |
| Frost Nova separation | Integrated | Root and short verified retreat pulse with clearance; not a full tactical disengagement algorithm. |
| Emergency potions | Experimental live validation | Health at <=35%; mana at <=20% with >=60% HP; verified ready bag slot, shared encounter allowance and legacy healing fallback. |
| In-combat bandaging | Experimental live validation | Last verified Polymorphed attacker, HP below 35%, stable health, eligible bandage, no Recently Bandaged and sufficient control time; observe channel and interrupt on damage/aura loss. #449 removes proximity-only veto and logs blocked reasons. |
| Tactical retreat | Planned | Choose escape route, use crowd control and withdraw, verify combat end, recover and defer encounter. |
| Other live classes | Planned | Some shared policy/profile components exist; complete live combat runtime remains Mage-specific. |

Sources: [Mage profile](../src/wotlkbuddy/combat/mage_profile.py), [defense](../src/wotlkbuddy/questing/defense.py), [controlled recovery](CONTROLLED_COMBAT_RECOVERY.md), [consumables](../src/wotlkbuddy/combat/consumables.py).

## 5. Recovery, equipment and character development

| Capability | Status | Current behavior |
| --- | --- | --- |
| Conjuration | Integrated | Maintain learned food and water reserves using verified inventory counts. |
| Rest and recovery | Integrated | Secure corpses first, eat/drink when out of combat; choose safer recovery terrain and restore buffs. |
| Ghost navigation | Integrated | Release spirit, identify corpse location, navigate/reclaim on appropriate floor and avoid unsafe resurrection where possible. |
| Repeat-death backoff | Integrated (session only) | Two observed deaths within 45 yards and ten minutes can defer known objective hotspots/receivers; not path-wide permanent exclusion. |
| Bag upgrades | Integrated | Equip larger bags or fill empty bag slots; verify inventory. |
| Cloth gear upgrades | Integrated | Mage-oriented stat/quality/level policy, compare currently worn gear and reward candidates. |
| Spell/rank training | Integrated | Check useful learned spells, normally revisit on level changes/even-level opportunities; respect actual trainer availability and cash. |
| Training funding | Integrated | Remember unaffordable ranks, sell protected-policy loot and retry when cash or level changes. |
| Talent progression | Integrated | Apply available points using Mage build policy and live verification. |
| First Aid | Integrated | Verified trainers and recipe tier; craft appropriate bandages, keep a stack of best learned tier, protect useful fabric; sell eligible excess. |

Sources: [session startup](../src/wotlkbuddy/questing/session_startup.py), [session training](../src/wotlkbuddy/questing/session_training.py), [inventory](../src/wotlkbuddy/questing/session_inventory.py), [First Aid](../src/wotlkbuddy/questing/first_aid.py).

## 6. Economy and supplies

| Capability | Status | Current behavior |
| --- | --- | --- |
| Looting | Integrated | Attempt quest and defensive corpses, confirm exact corpse and movement approach; handle empty corpses and defer when bags full. |
| Merchant sales | Integrated | Protect quest items, useful equipment, supplies, Hearthstone, potions and relevant cloth; verify sale and payment, skip ambiguous outcomes. |
| Bag pressure | Integrated | Recover minimum free space before rewards/pulls; opportunistic local sales after town activity. |
| Repairs | Integrated | Visit verified repair vendor when durability threshold requires; confirm transaction and avoid repeated futile trips. |
| Potion supplier data | Integrated (local asset) | Read-only realm vendor export; match local spawn, usable rank and authoritative merchant identity. |
| Potion purchases | Experimental live validation | Level 10+, aim for three usable health/mana potions, refill below two; 10% cash budget, 1,000c reserve, 120-yard local search, ten-minute visit cooldown, mana classes only. Zero-stock may justify local supplier visit outside a town errand. Exact live price, quantity, availability and payment/count confirmation. |
| Alchemy/Herbalism/Auction House | Planned / outside current scope | No automated gathering, crafting of potions or auction-house procurement. |

Sources: [vendor recovery](VENDOR_BAG_RECOVERY_V029.md), [potion procurement](POTION_PROCUREMENT.md), [purchasing code](../src/wotlkbuddy/questing/potion_procurement.py).

## 7. Memory, visibility and engineering

| Capability | Status | Current behavior |
| --- | --- | --- |
| Session state | Integrated | Per-character encounter, loot, terrain, offer, training, repair and delivery memories; temporary deferrals. |
| Checkpoint | Integrated (limited) | Restore recent same-character/map anchors, entrances and quest deferrals within a five-minute advisory window. |
| Persistent danger map | Planned | Current geographic death hazard memory does not survive restart and does not cover all route intersections. |
| HUD | Integrated | Current goal/action, numbered active priority (1 resurrection, 2 combat, 3 readiness, 4 inventory/loot, 5 training, 6 quests), and distance information where available. Live death/combat supersede the planned task; the planned task resumes on the display afterward. Priorities label activity categories, not a change to scheduler ordering. |
| Diagnostics | Integrated | Timestamped logs, evidence source, journal coverage, resource and failure details; support investigation of unexpected behavior. |
| Offline tests | Integrated | Quest/grind simulation, Python regression tests, Lua syntax/integrity, function-size policy. |
| Measured optimization | Planned | Record quest XP, combat XP, travel/rest/service time, deaths, drop rates and interventions; estimate expected XP per total time and improve ranking. |

## Acceptance criteria for the level 1–80 mission

A future validated release should complete a fresh supported character's leveling journey on the target realm with measured quest XP/hour, few avoidable deaths, low idle/retry time, sustainable resource reserves and no routine manual intervention. Track quest completions, quest XP versus incidental kill XP, elapsed time by activity, deaths, blocked objectives, manual interventions and expenditure. Compare performance between revisions rather than assuming a faster-looking combat loop improves total leveling throughput.

Do not interpret the present capability inventory as a guarantee of complete quest coverage, autonomous full-range leveling or successful execution on every private-server variant.
