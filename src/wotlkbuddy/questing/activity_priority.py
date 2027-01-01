"""What the bot is doing and why, for the run log.

Every activity belongs to one of five priority tiers. A higher tier always
pre-empts a lower one:

1 Stay alive  -- dead: recover the corpse safely
2 Combat      -- in a fight: defend, win it, loot it
3 Recover     -- health, mana and buffs before doing anything else
4 Get ready   -- readiness services before questing
5 Quest       -- accept, work and turn in quests

Nothing here changes movement, targeting or combat.
"""
from math import isfinite

TIERS = {1: 'Stay alive', 2: 'Combat', 3: 'Recover', 4: 'Get ready', 5: 'Quest'}

# kind -> (tier, what the bot is doing).
ACTIVITIES = {
    'resources': (3, 'Restore health, mana and buffs'),
    'preparation': (4, 'Check spells and hotbar'),
    'talents': (4, 'Spend talent points'),
    'training': (4, 'Learn class spells'),
    'firstaid': (4, 'Learn First Aid'),
    'bandages': (4, 'Craft bandages'),
    'gear': (4, 'Equip upgrades'),
    'repair': (4, 'Repair equipment'),
    'vendor': (4, 'Free bag space'),
    'potions': (4, 'Buy potions'),
    'herbs': (4, 'Gather herbs'),
    'brewing': (4, 'Brew potions'),
    'hearth': (4, 'Set hearthstone'),
    'flightpath': (4, 'Learn flight path'),
    'pickup': (5, 'Accept quests'),
    'objective': (5, 'Work quest objectives'),
    'delivery': (5, 'Turn in quests'),
}

CLIENT_ACTIVITIES = {
    'dead': (1, 'Recover corpse safely'),
    'danger': (1, 'Escape critical danger'),
    'combat': (2, 'Defend and win the fight'),
    'loot': (2, 'Loot the fight'),
}


def priority_label(kind):
    """'4 Get ready: Repair equipment'."""
    tier, label = ACTIVITIES.get(kind) or CLIENT_ACTIVITIES[kind]
    return f'{tier} {TIERS[tier]}: {label}'


def priority_text(kind, yards=None, detail=None):
    text = 'Priority ' + priority_label(kind)
    if detail:
        text += f' ({detail})'
    if yards is not None:
        text += f' | start ~{yards} yd'
    return text


def log_priority(text):
    from wotlkbuddy.live.console_log import log_console
    log_console(text)


def show_activity_priority(driver, kind, distance=None, detail=None):
    """Log a change of what he is busy with; the distance is a straight-line start estimate."""
    yards = (round(distance) if isinstance(distance, (int, float))
             and isfinite(distance) and 0 <= distance <= 999999 else None)
    if getattr(driver, '_priority_logged', None) != (kind, detail):
        log_priority(priority_text(kind, yards, detail))
        try:
            driver._priority_logged = kind, detail
        except AttributeError:
            pass


def objective_estimate(profile, selected, current):
    """Estimate distance to the selected objective's declared camp, not its giver."""
    origin = getattr(current, 'position', None)
    if origin is None:
        return None
    index = getattr(selected, 'profile_step', 0)
    steps = getattr(profile, 'steps', ())
    step = steps[index-1] if 0 < index <= len(steps) else None
    specs = (spec for q in getattr(profile, 'quests', ())
             if q.quest_id == selected.quest_id for spec in q.objectives)
    points = [p for spec in specs
              if step is None or (spec.kind == step.objective_type
                                  and spec.entry == step.entry)
              for p in spec.hotspots]
    return min((origin.distance_to(p) for p in points), default=None)


def show_objective_priority(driver, profile, selected, location):
    if location is None:
        return
    _, current = location()
    show_activity_priority(driver, 'objective', objective_estimate(profile, selected, current))


def show_resource_priority(driver, state, health_goal, mana_goal, restock, reserve):
    supply = state.mage_supplies
    resources = state.resources
    low = (state.player.health < health_goal*state.player.max_health or
           resources.mana < mana_goal*resources.max_mana)
    depleted = restock and (
        (getattr(supply, 'knows_conjure_water', False) and supply.water_count < reserve)
        or (getattr(supply, 'knows_conjure_food', False) and supply.food_count < reserve))
    if low or depleted:
        show_activity_priority(driver, 'resources')
