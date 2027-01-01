"""What the operator wants to know about his quests: how each compares with his level, and what happens to a finished one.

The operator 20261230: 'He hearthed and no explanation was given. I would love to see something like
"quest xxx 5 levels below current level ready to turn in now"'.
"""
from math import inf

from wotlkbuddy.questing import trips
from wotlkbuddy.questing.quest_batching import deliver_with_deferral  # noqa: F401 - goes with choose_and_tell


def compared(level, his):
    """'5 levels below him'"""
    if not level or level <= 0 or level == inf or not his:
        return ''
    gap = int(level)-his
    if gap == 0:
        return 'his level'
    return f'{abs(gap)} level{"s" if abs(gap) > 1 else ""} {"above" if gap > 0 else "below"} him'


def name_of(quest_id, catalog, his=None):
    """'Samophlange' (level 14, 4 levels below him), from the realm's catalogue."""
    node = getattr(catalog, 'records', {}).get(quest_id)
    rule = catalog.get(quest_id) if hasattr(catalog, 'get') else None
    title = repr(node.get('title')) if node is not None else f'quest {quest_id}'
    level = getattr(rule, 'level', 0)
    against = compared(level, his)
    return title + (f' (level {level}{f", {against}" if against else ""})' if level and level > 0 else '')


def names_of(quest_ids, db, his):
    from wotlkbuddy.questing.quest_metadata import metadata_for
    return ', '.join(name_of(q, metadata_for(db), his) for q in sorted(quest_ids or ()))


def on_the_way(log, name, point):
    """For the operator's log: where he is headed, whatever the length of the next leg."""
    log(f'On the way to {name}: XYZ ({point.x:.1f}, {point.y:.1f}, {point.z:.1f})')


def to_the_creature(log, goal):
    from wotlkbuddy.combat.mob_roles import realm_names
    on_the_way(log, realm_names().get(goal.entry) or 'what the quest needs', goal.position)


def next_for(quest, args, state, chosen, *, risky, distance):
    """What happens to this finished quest."""
    from wotlkbuddy.questing.leveling_plan import hand_ins_waiting, waits_until
    from wotlkbuddy.questing.quest_batching import failed_deliveries
    if chosen is not None and quest.quest_id == chosen.quest_id:
        return 'handing it in now'
    if quest.quest_id in hand_ins_waiting(state):
        return f'waiting until he is level {waits_until(quest.quest_id)}'
    if quest.quest_id in risky:
        return 'later, he died on the way there'
    if quest.quest_id in failed_deliveries(args, state):
        return 'later, he could not get there'
    if distance == inf:
        return 'later, it is handed in somewhere else'
    if chosen is not None:
        return f'after {chosen.title!r}'
    return 'after the work at his own level' if (quest.level or 0) > state.player.level else 'after the work nearer by'


def tell_ready(args, profile, state, current, chosen, log):
    """One line for each finished quest, and again when what happens to it changes."""
    from wotlkbuddy.questing.death_hazards import risky_receivers
    from wotlkbuddy.questing.delivery_readiness import can_visit_receiver
    from wotlkbuddy.questing.quest_batching import active_delivery_deferrals, receiver_distance, receiver_position
    told = args.__dict__.setdefault('_told_ready', {})
    # The game never calls a quest complete that only sends him to somebody (live 20261230-184258: two of them).
    ready = [q for q in state.quests if can_visit_receiver(profile, q)]
    waiting = active_delivery_deferrals(args, state)
    able = sum(q.quest_id not in waiting and receiver_position(profile, q.quest_id) is not None for q in ready)
    risky = risky_receivers(getattr(args, '_death_hazards', None), profile, state, current) if ready else ()
    for quest in sorted(ready, key=lambda q: (q.level or 0, q.quest_id)):
        with trips.on_foot():
            distance = receiver_distance(profile, quest.quest_id, current.position)
        plan = next_for(quest, args, state, chosen, risky=risky, distance=distance)
        if able > 1 and plan == 'handing it in now':
            plan += f', the quickest way round the {able} of them'
        if told.get(quest.quest_id) == plan:
            continue
        told[quest.quest_id] = plan
        level = compared(quest.level, state.player.level)
        log(f'Ready to hand in: {quest.title!r}' + (f' ({level})' if level else '')
            + (f', {distance:.0f} yards away' if distance != inf else '') + f': {plan}')


def choose_and_tell(args, profile, state, current, *, log, db=None):
    from wotlkbuddy.questing.quest_batching import choose_ready_turnin
    chosen = choose_ready_turnin(args, profile, state, current, log=log, db=db)
    tell_ready(args, profile, state, current, chosen, log)
    return chosen
