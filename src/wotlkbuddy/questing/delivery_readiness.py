"""Separate eligibility to visit a receiver from verified quest completion."""
from wotlkbuddy.questing.quest_requirements import load_quest_requirements
from wotlkbuddy.questing.scout_quests import scout_places


def can_visit_receiver(profile, quest):
    """Allow journal-complete or independently corroborated delivery-only quests.

    A visit is not reward authorization. The NPC dialogue must still confirm
    eligibility. Missing journal objectives alone are insufficient evidence.
    """
    if quest is None:
        return False
    if quest.complete:
        return True
    if quest.objectives:
        return False
    qid = quest.quest_id
    if qid in scout_places():
        return False            # a place to go to, and the journal lists no row for it (Test of Faith)
    if any(s.quest_id == qid and s.kind.casefold() == 'objective'
           for s in profile.steps):
        return False
    if any(q.quest_id == qid and q.objectives for q in profile.quests):
        return False
    receivers = [s for s in profile.steps if s.quest_id == qid
                 and s.kind == 'turnin' and s.supported and s.entry > 0
                 and s.npc_name and s.name == quest.title]
    if len(receivers) != 1:
        return False
    try:
        requirements = load_quest_requirements().get(qid)
    except (OSError, ValueError):
        return False
    return bool(requirements and not requirements.objectives
                and not requirements.time_allowed and not requirements.player_kills
                and requirements.reward_money >= 0
                and not requirements.flags & 2)  # exploration/event requirement


def active_receiver_candidate(profile, state, quest_id):
    return can_visit_receiver(profile, next(
        (q for q in state.quests if q.quest_id == quest_id), None))
