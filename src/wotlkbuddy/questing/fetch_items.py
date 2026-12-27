"""Get an item a quest needs before anything can be used, though the journal does not list it.

Zhevra carcasses to lure Ishamuhale, twenty skulls for a pike: the realm names
what they drop from or lie in ('fetch' and 'find' in quest_ways.tsv). The
ordinary hunt and the ordinary object work do it, watching his bags instead of
the journal.
"""
from dataclasses import replace

from wotlkbuddy.questing.object_prerequisites import MAX_FETCH_SECONDS, bag_journal
from wotlkbuddy.questing.profile import QuestSpec

SAME_AS = {'fetch': 'loot', 'find': 'pick'}
MOST_KILLS = 100        # what one hunt allows


def fetch_plans(quest_id, item, count, db, current):
    """The objectives that get him this many, objects that hold it first."""
    from wotlkbuddy.questing.quest_ways import quest_ways, spec_for
    ways = sorted((w for w in quest_ways().get(quest_id, ()) if w.way in SAME_AS and w.entry == item),
                  key=lambda w: w.way != 'find')
    specs = (spec_for(w._replace(way=SAME_AS[w.way], count=min(count, w.count)), db, current) for w in ways)
    return [s for s in specs if s]


def fetch_item(quest, item, count, *, profile, current, cap, driver, nav, db, pid, log, hunt=None, pick=None):
    """True once he carries it; False when nothing nearby gives it."""
    from wotlkbuddy.questing.combat import hunt_kill_objectives
    from wotlkbuddy.questing.gameobject_quests import execute_gameobject_quest, next_active_gameobject_quest
    from wotlkbuddy.questing.quest_ways import objective_steps
    from wotlkbuddy.questing.summon_quests import item_count
    plans = fetch_plans(quest.quest_id, item, count, db, current)
    if not plans:
        return False
    spec, one = plans[0], quest.quest_id
    log(f'{quest.title!r}: first {spec.count} {spec.realm_journal_name} from '
        + ', '.join(sorted({s.name or str(s.entry) for s in spec.sources})))
    item_count(item, cap=cap, driver=driver)
    for_it = replace(profile, quests=(QuestSpec(one, quest.title, (spec,)),),
                     steps=objective_steps(one, quest.title, (spec,)))
    bags = bag_journal(cap, cap().player.guid, one, item, spec.realm_journal_name, spec.count)
    if spec.sources[0].kind == 'mob':
        done = (hunt or hunt_kill_objectives)(
            profile=for_it, quest_id=one, pid=pid, capture=bags, driver=driver, nav=nav, spawns=db,
            collect_items=True, max_kills=MOST_KILLS, max_seconds=MAX_FETCH_SECONDS, log=log)
    else:
        goal = next_active_gameobject_quest(for_it, bags(), map_id=current.map_id)
        if goal is None:
            return False
        done = (pick or execute_gameobject_quest)(goal=goal, pid=pid, capture=bags, driver=driver, nav=nav,
                                                  max_seconds=MAX_FETCH_SECONDS, log=log)
    return done.objectives_complete
