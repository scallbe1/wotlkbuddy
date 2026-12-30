"""Global journal cooldown audit independent of the selected zone profile."""
from time import monotonic

from wotlkbuddy.questing.quest_priority import active_deferrals
from wotlkbuddy.questing.quest_batching import active_delivery_deferrals


def audit_deferrals(args, state, report, log, *, now=monotonic):
    stamp = now()
    objective_memory = getattr(args, '_quest_deferrals', None)
    delivery_memory = getattr(args, '_delivery_deferrals', None)
    owner = state.player.guid
    before = {k[1] for memory in (objective_memory, delivery_memory)
              if isinstance(memory, dict) for k in memory if k[0] == owner}
    objectives = active_deferrals(state, objective_memory, now=lambda: stamp)
    deliveries = active_delivery_deferrals(args, state, now=lambda: stamp)
    rows = []
    for quest in state.quests:
        qid = quest.quest_id
        expires = objectives.get(qid)
        kind = 'objective'
        if qid in deliveries:
            # One the leveling plan keeps for a higher level has no time in the memory: live 20261230-064402
            # looking it up there ended the run, twice, and he stood still for seven hours.
            expires = (delivery_memory or {}).get((owner, qid), float('inf'))
            kind = 'delivery'
        if expires is not None:
            rows.append({'quest_id': qid, 'title': quest.title, 'kind': kind,
                         'retry_in_seconds': (None if expires == float('inf')
                                              else max(0, round(expires-stamp)))})
    active = {r['quest_id'] for r in rows}
    reopened = sorted((before-active) & {q.quest_id for q in state.quests})
    if reopened:
        log(f'Global quest cooldown cleared: {reopened}; eligible for reassessment')
    if rows:
        log('Global deferred journal: '+ '; '.join(
            f"{r['quest_id']} {r['title']} ({r['kind']}, "
            + ('waits until he can win it)' if r['retry_in_seconds'] is None
               else 'after his other work)' if r['retry_in_seconds'] > 3600
               else f"retry in {r['retry_in_seconds']}s)")
            for r in rows))
    report['deferred_journal'] = rows
    return rows
