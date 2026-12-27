"""Accept uniquely observed quest offers from one explicitly verified NPC.

Quest IDs are learned only from *new* journal entries after acceptance; an
untagged quest-frame detail is never accepted without prior verified menu click.
"""
from __future__ import annotations

from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.live.quest_history import finished
from wotlkbuddy.questing.instant_quests import past_progress, repeatable_quests
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.questing.dialog_cleanup import dismiss_quest_dialog
from wotlkbuddy.questing.aggro_recovery import guard_interaction_aggro
from wotlkbuddy.questing.profile import QuestingProfile, condition_value
from wotlkbuddy.questing.quest_metadata import character_tokens

# quest id -> monotonic() when it was accepted from an NPC this run. Accepting
# an escort quest starts the NPC walking (Escorting Erland, see escort.py).
ACCEPTED_AT = {}


def accepted_now(quest_id, what, log):
    ACCEPTED_AT[quest_id] = monotonic()
    log(f'Accepted {what}')


def matching_direct_offer(profile, state, npc_id, npc_name, confirmed_completed=(), *, panel='detail'):
    """Resolve repeated titles using explicit ID or verified profile chain order."""
    d=state.dialog
    if profile is None or d is None or d.kind!=panel or not d.title:
        return None
    guid_entry = creature_entry_from_guid(state.player.target_guid)
    active={q.quest_id for q in state.quests}
    done={qid for qid,complete in state.quest_completions if complete}|set(confirmed_completed)
    race,cls=character_tokens(state)
    matching=[(index,step) for index,step in enumerate(profile.steps)
              if step.kind=='pickup' and step.supported and step.entry==npc_id and
              step.npc_name in ('',npc_name) and step.name==d.title and
              step.quest_id>0 and d.quest_id in (0,step.quest_id) and
              # Creature givers must match the target GUID's entry and name.
              # Object givers report a spawn GUID and often no target name
              # (a cursor-clicked game object is not a unit target), so their
              # identity rests on the exact displayed title + giver name +
              # profile entry instead.
              (step.giver_type=='object' or
               (state.player.target_name==npc_name and guid_entry==npc_id))]
    candidates={}
    for index,step in matching:
        if step.quest_id in active or step.quest_id in done:
            continue
        if any(condition_value(expr,level=state.player.level,race=race,class_name=cls,
                active_quests=active,completed_quests=done) is not True for expr in step.conditions):
            continue
        if not d.quest_id and len({s.quest_id for _,s in matching})>1:
            # Only a previous same-title chain hand-in is evidence of chain
            # progression. Do not block independent quests at this giver.
            previous_ids={s.quest_id for i,s in matching if i<index}
            prerequisites={s.quest_id for s in profile.steps[:index]
                           if s.kind=='turnin' and s.quest_id in previous_ids}
            # If the XML lists repeated titles without intervening turn-ins,
            # leave the ambiguity unresolved instead of choosing by order.
            if previous_ids-prerequisites:
                return None  # No proven chain structure; title alone is ambiguous.
            if not prerequisites.issubset(done) or prerequisites&active:
                continue
        candidates[step.quest_id]=step
    return next(iter(candidates.values())) if len(candidates)==1 else None


def remaining_profile_pickups(profile, snapshot, npc_id, npc_name, confirmed_completed=()):
    if profile is None:
        return None  # Generic menu-only callers may still have offers.
    active={q.quest_id for q in snapshot.quests}
    done={qid for qid,complete in snapshot.quest_completions if complete} | set(confirmed_completed)
    result=[]
    for step in profile.steps:
        if (step.kind!='pickup' or not step.supported or step.entry!=npc_id or
                step.npc_name not in ('',npc_name) or step.quest_id<=0 or
                step.quest_id in active or step.quest_id in done):
            continue
        result.append(step.quest_id)
    return result


def filter_recovery_offers(visible, profile, npc_id, allowed_quest_ids):
    """Limit catch-up to the requested native quest titles."""
    if allowed_quest_ids is None:
        return visible
    titles={s.name for s in profile.steps if s.kind=='pickup' and
            s.entry==npc_id and s.quest_id in allowed_quest_ids}
    return [o for o in visible if o.title in titles]


def interaction_capture(capture,guid,driver,log):
    state=capture()
    guard_interaction_aggro(state,owner=guid,driver=driver,capture=capture,log=log)
    return state


def _offer_identity_confirmed(s: ClientTelemetry, *, npc_name: str,
                              npc_id: int, object_giver: bool) -> bool:
    if object_giver:
        # The dialog opened at the object's coordinates is checked against
        # the expected quest ids; 3.3.5 telemetry cannot verify the object.
        return True
    return (s.player.target_name == npc_name and
            creature_entry_from_guid(s.player.target_guid) == npc_id)


def offer_selection_command(option,source):
    if option.ui_button is not None:
        prefix = 'GossipTitleButton' if source == 'gossip' else 'QuestTitleButton'
        return f'/click {prefix}{option.ui_button}'
    api = 'SelectGossipAvailableQuest' if source == 'gossip' else 'SelectAvailableQuest'
    return f'/run {api}({option.index})'


def verify_menu_selection(verified,option,source):
    same = (verified.dialog and verified.dialog.kind == source and
            len([o for o in verified.available_quest_menu
                 if o.title == option.title and o.source == source]) == 1 and
            option in verified.available_quest_menu)
    if not same:
        raise LiveControlError('Available quest list changed before selection')


def note_no_offer(driver,log,message):
    driver.last_offer_panel_checked=True
    log(message)


def selected_panel(verified, option, source, fresh, now, *, driver, log):
    # The 3.3.5 UI and our read-only addon update asynchronously. The
    # first fresh telemetry frame after /click can still show the previous
    # gossip menu or a transitional 'none' panel. Do not treat that as a
    # failed quest identity, and NEVER accept it as a quest detail either.
    # Wait a bounded time for a matching detail, fail immediately on any
    # different explicit quest title, then require a second matching frame.
    deadline = now() + 7
    last = verified
    detail = None
    observed = 'no fresh frame'
    while now() < deadline:
        frame = fresh(last, timeout=min(2, max(.4, deadline - now())))
        last = frame
        ui = frame.dialog
        observed = ('missing dialogue' if ui is None else
                    f'{ui.kind} id={ui.quest_id} title={ui.title!r}')
        if ui is None:
            continue
        if ui.kind == 'progress' and ui.title == option.title:
            frame = past_progress(frame, driver=driver, fresh=fresh, now=now, log=log)
            ui = frame.dialog
            if ui is None or ui.kind != 'reward':
                raise LiveControlError(f'{option.title!r} asks for something he does not have')
        if ui.kind in ('detail', 'reward'):
            if ui.title not in ('', option.title) or (ui.kind == 'reward' and not ui.title):
                raise LiveControlError(
                    f'Wrong quest detail after selecting {option.title!r}: '
                    f'{observed}; no quest accepted')
            detail = frame
            break
        if ui.kind not in (source, 'none'):
            raise LiveControlError(
                f'Unexpected quest window after selecting {option.title!r}: '
                f'{observed}; no quest accepted')
    if detail is None:
        raise LiveControlError(
            f'Timed out waiting for detail for {option.title!r}; '
            f'last observed {observed}; no quest accepted')
    return detail


def claim_instant_reward(state, target, *, profile, npc_id, npc_name, allowed,
                         completed, driver, fresh, now, log):
    """Some available quests go straight to reward without entering the journal."""
    def match(frame):
        ui = frame.dialog
        if (not target or frame.player.target_guid != target or not ui or
                ui.kind != 'reward' or not ui.title or ui.required_money != 0 or
                ui.reward_choices is None or any(q.title == ui.title for q in frame.quests)):
            return None
        step = matching_direct_offer(profile, frame, npc_id, npc_name, completed, panel='reward')
        if (step is None or step.giver_type == 'object' or
                (allowed is not None and step.quest_id not in allowed)):
            return None
        return step

    step = match(state)
    if step is None:
        raise LiveControlError(f'{npc_name}: unverified instant reward {state.dialog.title!r}; no submission')
    again = fresh(state)
    if match(again) != step or again.dialog != state.dialog or again.reward_choices != state.reward_choices:
        raise LiveControlError('Instant quest reward changed before submission')
    choice = 0
    if again.dialog.reward_choices:
        from wotlkbuddy.questing.turnin import select_mage_reward, select_vendor_reward
        options, count = again.reward_choices, again.dialog.reward_choices
        selected = select_mage_reward(options,count) or select_vendor_reward(options,count)
        if selected is None:
            raise LiveControlError('Instant quest reward choices could not be verified')
        choice = selected.index
    log(f'{npc_name}: {step.name!r} ({step.quest_id}) opened directly at reward; claiming option {choice}')
    driver.chat(f'/run GetQuestReward({choice})')
    deadline = now()+10
    last, closed = again, 0
    while now() < deadline:
        last = fresh(last)
        if dict(last.quest_completions).get(step.quest_id) is True:
            log(f'Completed {step.name!r} ({step.quest_id}); server history confirmed')
            return step.quest_id
        closed = closed+1 if last.dialog is not None and last.dialog.kind != 'reward' else 0
    if closed > 3 and step.quest_id in repeatable_quests():
        # The server lists no repeatable quest as finished; a refused reward leaves its window open.
        finished(last, {step.quest_id})     # once is enough: the item goes with it
        log(f'Completed {step.name!r} ({step.quest_id}); the reward window closed')
        return step.quest_id
    raise LiveControlError(f'Instant quest {step.quest_id} reward submitted once; completion unverified')


def accept_npc_offers(
    *, npc_name: str, npc_id: int, capture: Callable[[], ClientTelemetry],
    driver, max_quests: int = 4, profile: QuestingProfile | None = None,
    accept_existing_detail: bool = False, confirmed_completed: tuple[int,...] = (),
    allowed_quest_ids: frozenset[int] | None = None,
    object_giver: bool = False,
    sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    log: Callable[[str], None] = lambda _: None,
) -> tuple[int, ...]:
    if not 1 <= max_quests <= 8:
        raise ValueError('Invalid quest acceptance budget')
    first = capture()
    guid = first.player.guid
    accepted = []

    def guard(s: ClientTelemetry):
        guard_interaction_aggro(s,owner=guid,driver=driver,capture=capture,log=log)
        if not _offer_identity_confirmed(s, npc_name=npc_name, npc_id=npc_id, object_giver=object_giver):
            raise LiveControlError(f'{"Object" if object_giver else "NPC"} {npc_name} or player changed during quest acceptance')

    def fresh(previous: ClientTelemetry, *, timeout=7) -> ClientTelemetry:
        deadline = now() + timeout
        while now() < deadline:
            sleep(.3)
            s = capture()
            guard(s)
            if s.sequence != previous.sequence:
                return s
        raise LiveControlError('Quest telemetry stalled')

    def claim(frame, target):
        if object_giver:
            raise LiveControlError('NPC reward requires a verified creature giver')
        quest = claim_instant_reward(frame, target, profile=profile, npc_id=npc_id,
            npc_name=npc_name, allowed=allowed_quest_ids, completed=confirmed_completed,
            driver=driver, fresh=fresh, now=now, log=log)
        from wotlkbuddy.questing.gear_review import review_change
        current, _ = review_change(frame, dismiss(), capture=capture, driver=driver,
                                   log=log, reward=True, sleep=sleep)
        accepted.append(quest)
        return current

    guard(first)
    state = first

    def dismiss() -> ClientTelemetry:
        return dismiss_quest_dialog(
            capture=lambda: interaction_capture(capture,guid,driver,log), driver=driver, expected_guid=guid,
            sleep=sleep, now=now, log=log)

    for _ in range(max_quests):
        # A confirmed acceptance is useful progress even if the NPC has no
        # more dialogue. Do not reopen a known exhausted profile giver.
        if accepted and remaining_profile_pickups(profile,state,npc_id,npc_name,confirmed_completed)==[]:
            log(f'{npc_name}: all current profile pickups handled; resuming quest progression')
            break
        opened_by_us = False
        verified_existing = (accept_existing_detail and not accepted and
                             matching_direct_offer(profile,state,npc_id,npc_name,confirmed_completed) is not None)
        baseline_journal = {q.quest_id: q.title for q in state.quests}
        if state.dialog is None:
            raise LiveControlError('Quest menu telemetry missing')
        if (accept_existing_detail and not accepted and not object_giver and state.dialog.kind == 'reward'
                and matching_direct_offer(profile,state,npc_id,npc_name,confirmed_completed,panel='reward')):
            state = claim(state, state.player.target_guid)
            break
        if state.dialog.kind not in ('gossip', 'greeting') and not verified_existing:
            # An incomplete active quest can open a 'progress' screen after
            # accepting another quest. Closing it is not a turn-in action.
            if state.dialog.kind != 'none':
                state = dismiss()
            guard(state)
            baseline_journal = {q.quest_id: q.title for q in state.quests}
            previous_target = state.player.target_guid
            driver.interact()
            opened_by_us = True
            deadline = now() + 7
            previous = state
            while now() < deadline:
                state = fresh(previous, timeout=min(2, max(.4, deadline - now())))
                previous = state
                if state.dialog is not None and state.dialog.kind != 'none':
                    break
            if state.dialog is None or state.dialog.kind == 'none':
                if (accepted or allowed_quest_ids is not None or profile is not None) and state.dialog is not None and state.dialog.kind=='none':
                    # Fresh telemetry and exact NPC identity were verified by
                    # fresh(). A silent NPC after success is not a failed pickup.
                    log(f'{npc_name}: no verifiable offer after {len(accepted)} confirmed pickup(s); deferring')
                    break
                raise LiveControlError(
                    f'{npc_name}: interaction opened no verifiable quest dialogue')
        if opened_by_us and not object_giver:
            state = past_progress(state, driver=driver, fresh=fresh, now=now, log=log)
        if opened_by_us and state.dialog.kind == 'reward' and not object_giver:
            state = claim(state, previous_target)
            break
        if state.dialog.kind == 'detail' and (opened_by_us or verified_existing):
            # A direct detail requires a unique eligible pickup from this verified giver.
            if profile is None:
                raise LiveControlError(
                    f'{npc_name}: direct quest detail requires a Horde quest '
                    'profile to verify quest ID/title; no quest accepted')
            observed_title = state.dialog.title
            if not observed_title:
                raise LiveControlError(
                    f'{npc_name}: direct quest detail has no visible title; '
                    'no quest accepted')
            step=matching_direct_offer(profile,state,npc_id,npc_name,confirmed_completed)
            if allowed_quest_ids is not None and (step is None or step.quest_id not in allowed_quest_ids):
                state=dismiss()
                break
            if step is None:
                raise LiveControlError(
                    f'{npc_name}: unverified direct offer {observed_title!r} '
                    f'id={state.dialog.quest_id}; no unique eligible profile chain step; no quest accepted')
            if (state.dialog.quest_id not in (0, step.quest_id) or
                    step.quest_id in baseline_journal or
                    (state.dialog.quest_id==0 and any(title == observed_title for title in baseline_journal.values())) or
                    dict(state.quest_completions).get(step.quest_id, False)):
                raise LiveControlError(
                    f'{npc_name}: direct offer {observed_title!r} conflicts with '
                    'its verified quest ID or active/completed journal; no acceptance')
            confirmed = fresh(state)
            if (confirmed.dialog is None or confirmed.dialog.kind != 'detail' or
                    confirmed.dialog.title != observed_title or
                    matching_direct_offer(profile,confirmed,npc_id,npc_name,confirmed_completed)!=step):
                raise LiveControlError(
                    f'{npc_name}: direct quest detail changed before accepting '
                    f'{observed_title!r}; no acceptance')
            guard(confirmed)
            log(f'{npc_name}: verified direct/chained profile quest '
                f'{observed_title!r} (quest {step.quest_id}); accepting')
            driver.chat('/run AcceptQuest()')
            previous = confirmed
            deadline = now() + 9
            accepted_state = None
            while now() < deadline:
                current = fresh(previous, timeout=min(3, max(.4, deadline - now())))
                previous = current
                new_quests = [(q.quest_id, q.title) for q in current.quests
                              if q.quest_id not in baseline_journal]
                if len(new_quests) == 1 and new_quests[0] == (
                        step.quest_id, observed_title):
                    accepted_state = current
                    break
                if new_quests:
                    raise LiveControlError(
                        f'{npc_name}: wrong quest added after direct offer: '
                        f'{new_quests!r}; stopping')
            if accepted_state is None:
                raise LiveControlError(
                    f'{npc_name}: direct offer {observed_title!r} was not '
                    'confirmed in the journal after AcceptQuest()')
            accepted.append(step.quest_id)
            accepted_now(step.quest_id, f'{observed_title!r} (quest {step.quest_id}) — journal confirmed from direct NPC detail', log)
            state = dismiss()
            # A direct detail is a single observed offer, not evidence of
            # another available quest. Rediscover later using a fresh journal.
            log(f'{npc_name}: direct offer handled; resuming quest progression')
            break
        if state.dialog.kind not in ('gossip', 'greeting'):
            if state.dialog.kind in ('progress', 'reward', 'detail'):
                note_no_offer(driver,log,f'{npc_name}: saw {state.dialog.kind} panel, not available '
                    'quests; closing without quest completion')
                state = dismiss()
                break
            raise LiveControlError('Unexpected quest UI while gathering offers')
        source = state.dialog.kind
        visible = [o for o in state.available_quest_menu
                   if o.source == source and o.title]
        if not visible:
            note_no_offer(driver,log,f'{npc_name}: no additional quest offers in verified {source} list')
            state = dismiss()
            break
        visible=filter_recovery_offers(visible,profile,npc_id,allowed_quest_ids)
        if not visible:
            state=dismiss()
            break
        visible.sort(key=lambda o: o.index)
        option = visible[0]
        if len([o for o in visible if o.title == option.title]) != 1:
            raise LiveControlError('Ambiguous duplicate available quest title')
        verified = fresh(state)
        verify_menu_selection(verified,option,source)
        previous_quests = {q.quest_id: q.title for q in verified.quests}
        command = offer_selection_command(option,source)
        log(f'{npc_name}: selecting observed quest {option.title!r}: {command}')
        driver.chat(command)
        detail = selected_panel(verified, option, source, fresh, now, driver=driver, log=log)
        if detail.dialog.kind == 'reward':
            state = claim(detail, verified.player.target_guid)
            break
        # Require a second independent, consistent detail frame immediately
        # after the first observed detail. A blank title is only authorized by
        # our fresh unique menu selection in this same invocation.
        again = fresh(detail)
        if (again.dialog is None or again.dialog.kind != 'detail' or
                again.dialog.title not in ('', option.title) or
                (detail.dialog.quest_id and again.dialog.quest_id and
                 detail.dialog.quest_id != again.dialog.quest_id)):
            after = ('missing dialogue' if again.dialog is None else
                     f'{again.dialog.kind} id={again.dialog.quest_id} '
                     f'title={again.dialog.title!r}')
            raise LiveControlError(
                f'Selected quest detail changed before acceptance: '
                f'{detail.dialog!r} -> {after}; no quest accepted')
        if allowed_quest_ids is not None:
            matched=matching_direct_offer(profile,again,npc_id,npc_name,confirmed_completed)
            if matched is None or matched.quest_id not in allowed_quest_ids:
                state=dismiss()
                break
        driver.chat('/run AcceptQuest()')
        deadline = now()+9
        last = again
        result = None
        while now() < deadline:
            last = fresh(last, timeout=3)
            new = [(q.quest_id,q.title) for q in last.quests
                   if q.quest_id not in previous_quests]
            matches = [qid for qid,title in new if title == option.title]
            if len(new) == 1 and len(matches) == 1:
                result = matches[0]
                break
        if result is None:
            raise LiveControlError(
                f'Acceptance of {option.title!r} not uniquely confirmed in quest journal')
        if allowed_quest_ids is not None and result not in allowed_quest_ids:
            raise LiveControlError('Accepted quest outside verified recovery set')
        accepted.append(result)
        accepted_now(result, f'{option.title!r} (quest {result}) — journal confirmed', log)
        # Close any leftover quest/progress/gossip screen before trying the
        # next offer. Otherwise Interact can open an active quest progress panel
        # and leave that panel over a *different* NPC's gossip window.
        state = dismiss()
        if profile is not None and len(visible)==1:
            # Do not open a speculative progress window simply because a
            # future profile pickup has not yet been completed.
            log(f'{npc_name}: final observed eligible menu offer handled; resuming quest progression')
            break
    # Whether we accepted zero or four quests, finish with no quest UI open.
    if state.dialog is not None and state.dialog.kind != 'none':
        dismiss()
    return tuple(accepted)
