"""Recheck the same giver after reward confirmation, before walking away."""
from dataclasses import replace

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.questing.group_quests import is_group_quest, not_for_him
from wotlkbuddy.questing.profile import OrderStep, condition_value
from wotlkbuddy.questing.quest_metadata import character_tokens
from wotlkbuddy.questing.quest_offers import accept_npc_offers, remaining_profile_pickups


def followup_profile(profile, catalog, state, npc_id, name, completed):
    """A newly unlocked pickup may have been absent at phase start."""
    if not isinstance(getattr(catalog, 'givers', None), dict):
        return profile
    known = {s.quest_id for s in profile.steps if s.kind == 'pickup' and s.entry == npc_id}
    active = {q.quest_id for q in state.quests}
    done = {qid for qid, flag in state.quest_completions if flag} | {completed}
    extra = []
    for qid in sorted(catalog.givers.get(('creature', npc_id), ())):
        if qid in known or qid in active or qid in done or is_group_quest(qid):
            continue
        if catalog.discovery_eligible(catalog.get(qid), state, active, done):
            extra.append(OrderStep('pickup', qid, catalog.records[qid].attrib['title'],
                                   npc_id, npc_name=name))
    return replace(profile, steps=(*profile.steps, *extra)) if extra else profile


def retarget_giver(state, npc_id, name, *, capture, driver, sleep, log):
    """Select the giver again when the hand-in left another target (or none).

    Live 20261219-200007: the A Recipe For Death hand-in levelled him to 16,
    the target changed, the follow-up was skipped, and he walked off to the
    trainer without the sequel Master Apothecary Faranell was offering.
    """
    select = getattr(driver, 'target_objective_name', None)
    if not callable(select) or not select(name):
        return None
    for _ in range(6):
        sleep(.25)
        frame = capture()
        if (not frame.truncated and frame.player.guid == state.player.guid
                and frame.player.target_name == name
                and creature_entry_from_guid(frame.player.target_guid) == npc_id):
            log(f'{name}: target lost after hand-in; selected again for follow-up offers')
            return frame
    return None


def accept_followup(profile, state, npc_id, name, completed, *, capture, driver, sleep, now, log):
    if state.player.target_name != name or creature_entry_from_guid(state.player.target_guid) != npc_id:
        again = retarget_giver(state, npc_id, name, capture=capture, driver=driver, sleep=sleep, log=log)
        if again is None:
            log(f'{name}: target changed after hand-in and could not be selected again; skipping follow-up')
            return ()
        state = again
    owner, target = state.player.guid, state.player.target_guid
    pending = remaining_profile_pickups(profile, state, npc_id, name, (completed,))
    race, cls = character_tokens(state)
    active = {q.quest_id for q in state.quests}
    done = {qid for qid, flag in state.quest_completions if flag} | {completed}
    allowed = frozenset(s.quest_id for s in profile.steps
        if s.kind == 'pickup' and s.supported and s.giver_type != 'object'
        and not not_for_him(s.quest_id, state.player.level)
        and s.entry == npc_id and s.npc_name in ('',name) and s.quest_id in pending
        and all(condition_value(expr, level=state.player.level, race=race, class_name=cls,
                                active_quests=active, completed_quests=done) is True
                for expr in s.conditions))
    if not allowed:
        log(f'{name}: no remaining eligible pickup' + (f' after quest {completed}' if completed else ''))
        return ()

    def same_giver():
        frame = capture()
        if (frame.player.guid != owner or frame.player.target_guid != target
                or frame.player.target_name != name or frame.truncated):
            raise LiveControlError('Player or giver changed during follow-up')
        return frame

    log(f'{name}: checking quest offers' + (f' after quest {completed}' if completed else '')
        + f' (eligible {sorted(allowed)})')
    return accept_npc_offers(npc_name=name, npc_id=npc_id, capture=same_giver, driver=driver,
        profile=profile, max_quests=1, accept_existing_detail=True,
        allowed_quest_ids=allowed, confirmed_completed=(completed,), sleep=sleep, now=now, log=log)
