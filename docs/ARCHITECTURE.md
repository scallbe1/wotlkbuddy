# Combat Architecture: Three Layers

Design principle established 2026-11-29 (the operator): the combat framework is
class-independent, but the tactics are class-specific. A Priest should
never be made to behave like a Mage merely because both wear cloth
armor; they survive in fundamentally different ways.

## Layer 1 — Encounter assessment (shared)

Identifies enemies, their roles (healer vs. melee), nearby threats,
terrain, escape routes, and whether the encounter is worth attempting.
Class-agnostic by construction: it answers *what is out there*, never
*what spell to press*.

Home today: the survey/awareness modules (`questing/encounter.py`,
combat awareness survey), healer identification, linked-threat grouping,
aggro recovery assessment.

## Layer 2 — Class-specific tactical planning

Declares **what the plan is trying to accomplish**, not merely which
spells to cast. Example declarations:

- Mage: "control the healer or highest-risk caster; damage the
  uncontrolled attacker first" (Polymorph + Frost Nova + distance).
- Priest (future, level 12): "absorb incoming damage; eliminate the
  healer; maintain sufficient health to survive the remaining attacker"
  (Power Word: Shield, healing, focus fire — Psychic Scream only exists
  from level 14, and fear near other enemies is dangerous).

Tactics are selected from **the abilities the character actually has**,
not from the class name: a level 12 mage and a level 40 mage have very
different capabilities, and a Priest's plan changes as it learns spells
and talents.

Home today: `combat/tactics.py` (`control_rules` selects from bound
actions and verified casts; the class token is only a compatibility
fallback for telemetry that reports neither; `declared_intents` is
logged when a control plan is confirmed: `Tactical plan: ...`).

Adding a class means adding a planner module beside `tactics.py` (or
entries in its ability map) — never editing the engine.

## Layer 3 — Execution and verification (shared)

Targeting, movement, casting, telemetry, cooldowns, and confirming an
ability actually worked (target aura present, count deltas, telemetry
rows) rather than assuming a button press took effect.

Home today: `combat/crowd_control.py` execution paths, `live/` telemetry
codec and control, gear/consumable verification patterns (`/use` count
deltas, `/cast` conjuration deltas, aura polling).

## Where class names still legitimately appear

Guards such as `class_token == 'MAGE'` in quest/service flows are
session preconditions ("this build's safety tooling assumes a mage"),
not tactical decisions. The tactical layer itself must never treat the
label as a capability.
