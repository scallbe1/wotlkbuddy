"""Profile-driven guarded quest turn-in using observed WoW 3.3.5a UI.

No assumption that a quest disappearing from the journal proves completion.
Never uses unverified NPC selection or reward choices. Does not navigate.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from math import isfinite
from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing import reward_retry
from wotlkbuddy.questing.interaction import QuestInput
from wotlkbuddy.questing.profile import QuestingProfile
from wotlkbuddy.live.codec import ClientTelemetry, QuestRewardChoice
from wotlkbuddy.live.chat_sync import say_again
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.faction_catalog import faction_of
from wotlkbuddy.live.xp_log import XP


@dataclass(frozen=True)
class QuestTurninReport:
    character: str
    quest_id: int
    npc_name: str
    npc_id: int
    status: str
    explanation: str
    target_confirmed: bool = False
    dialog_confirmed: bool = False
    reward_submitted: bool = False
    history_confirmed: bool = False
    followup_quest_ids: tuple[int,...] = ()
    completion_evidence: str = ''

    def to_dict(self) -> dict:
        return asdict(self)


def select_mage_reward(options: tuple[QuestRewardChoice, ...],
                       count: int) -> QuestRewardChoice | None:
    """Choose a unique, verified, equippable Mage option; never guess a UI index.

    The priorities are deliberately simple: general Mage cloth gear first,
    cloak/accessories next; higher item level breaks ties within a tier.
    Unknown slots or ambiguous equal-scoring choices require manual selection.
    """
    if not 1 <= count <= 12 or len(options) != count or \
            {o.index for o in options} != set(range(1, count + 1)):
        return None
    usable = [o for o in options if o.usable is True and o.name]
    if len(usable) == 1:
        return usable[0]
    if not usable:
        return None
    priorities = {
        'INVTYPE_HEAD': 40, 'INVTYPE_SHOULDER': 40, 'INVTYPE_CHEST': 40,
        'INVTYPE_ROBE': 40, 'INVTYPE_WRIST': 40, 'INVTYPE_HAND': 40,
        'INVTYPE_WAIST': 40, 'INVTYPE_LEGS': 40, 'INVTYPE_FEET': 40,
        'INVTYPE_CLOAK': 30, 'INVTYPE_NECK': 30, 'INVTYPE_FINGER': 30,
        'INVTYPE_TRINKET': 30,
        # A weapon is not an accessory. Live Arlan 20261217-043811 at Anastasia
        # Hartwell offered the Arcane Staff (two-hand) against the Arcane Orb
        # (holdable); both scored thirty, equal item levels made the choice
        # ambiguous, and the price fallback bought the orb because it sells for
        # more. A caster's staff outranks cloth; an off-hand ornament trails it.
        'INVTYPE_HOLDABLE': 20,
        'INVTYPE_RANGEDRIGHT': 35, 'INVTYPE_WEAPON': 40,
        'INVTYPE_2HWEAPON': 45, 'INVTYPE_WEAPONMAINHAND': 40,
    }
    if any(o.equip_slot not in priorities or o.item_level < 0 for o in usable):
        return None
    ranked = sorted(usable, key=lambda o: (
        priorities[o.equip_slot], o.item_level), reverse=True)
    if len(ranked) > 1 and (
            priorities[ranked[0].equip_slot], ranked[0].item_level) == (
            priorities[ranked[1].equip_slot], ranked[1].item_level):
        return None
    return ranked[0]


def select_vendor_reward(options: tuple[QuestRewardChoice, ...],
                         count: int) -> QuestRewardChoice | None:
    """Select the greatest verified total copper value, regardless of usability.

    Equal values use the first displayed index. Missing prices or item IDs
    must not be mistaken for zero-value items.
    """
    if (not 1 <= count <= 12 or len(options) != count or
            {o.index for o in options} != set(range(1,count+1)) or
            any(not o.name or o.item_id<=0 or o.vendor_price is None or
                o.vendor_price<0 or o.quantity<=0 for o in options)):
        return None
    return max(options,key=lambda o:(o.vendor_price*o.quantity,-o.index))


def wait_for_turnin_frame(pred, *, last, player, capture, guard, sleep, now,
                          timeout, log, opening=False):
    """Wait without sending input; tolerate incomplete frames only while opening UI."""
    deadline = now() + timeout
    incomplete = None
    while now() < deadline:
        guard()
        sleep(.15)
        try:
            state = capture()
        except ValueError:
            continue
        guard()
        if state.player.guid != player.guid or state.player.name != player.name:
            raise LiveControlError('Character identity changed during quest turn-in')
        if state.player.dead or state.player.in_combat:
            reason = 'death' if state.player.dead else 'combat'
            raise LiveControlError(f'Player entered {reason} during quest turn-in')
        if state.sequence == last.sequence:
            continue
        if state.truncated or state.dialog is None:
            reason = 'truncated telemetry' if state.truncated else 'quest dialog record missing'
            if not opening:
                raise LiveControlError(f'Quest turn-in interrupted: {reason} (frame {state.sequence})')
            if incomplete is None:
                log(f'Quest dialogue opening: {reason}; waiting for a complete fresh frame without further input')
            incomplete = reason
            continue
        incomplete = None
        last = state
        if pred(state):
            return state, last
    if incomplete is not None:
        raise LiveControlError(f'Quest dialogue opening timed out: {incomplete}; no further quest input sent')
    return None, last


def typed_twice(driver, capture, npc_name, wait_for, guard, log, sleep):
    """His name, and once more when that did not make him the target."""
    command = '/targetexact ' + npc_name
    driver.chat(command)
    if wait_for(lambda s: s.player.target_name == npc_name) is not None:
        return True
    guard()
    say_again(driver, capture, command, log, sleep=sleep)
    return wait_for(lambda s: s.player.target_name == npc_name) is not None


def turnin_profile_quest(
    profile: QuestingProfile, *, quest_id: int,
    capture: Callable[[], ClientTelemetry],
    driver: QuestInput, character: str | None = None,
    expected_guid: str | None = None, timeout: float = 8.0,
    sleep: Callable[[float], None] = real_sleep,
    now: Callable[[], float] = monotonic,
    progress: Callable[[str], None] | None = None,
) -> QuestTurninReport:
    """Verify, open, and turn in *one* quest. NPC must be within interact range.

    3.3.5 QuestFrame: progress -> CompleteQuest() -> reward -> GetQuestReward(0).
    Prefer verified Mage equipment; otherwise choose the highest verified
    vendor value. No required payment. Verify server completion history.
    """
    if not isfinite(timeout) or not 2 <= timeout <= 20:
        raise ValueError('timeout must be 2..20 seconds')
    notify = progress or (lambda _: None)
    if quest_id <= 0:
        raise ValueError('Valid profile quest ID required')
    step = next((s for s in profile.steps if s.kind == 'turnin' and
                 s.quest_id == quest_id and s.npc_name and s.entry > 0 and s.name
                 and s.supported and s.giver_type!='object'), None)
    if step is None:
        raise LiveControlError(f'Unverified quest {quest_id} turn-in NPC in Horde quest profile')
    npc_name, npc_id, expected_title = step.npc_name, step.entry, step.name
    state = capture()
    player = state.player
    if (state.truncated or not player.name or not player.guid or
            (character is not None and player.name != character) or
            (expected_guid is not None and player.guid != expected_guid) or
            player.dead or player.in_combat):
        raise LiveControlError('Character identity changed, death, combat, or truncated telemetry')
    if state.resources is None or state.resources.class_token.upper() != 'MAGE' or \
            faction_of(state.resources.race_token) is None:
        raise LiveControlError('Verified Mage telemetry required')
    if state.dialog is None:
        raise LiveControlError('Quest UI telemetry missing; reinstall updated addon')

    def report(status: str, explanation: str, *, target=False, dialog=False,
               submitted=False, history=False, followup=(), evidence='') -> QuestTurninReport:
        return QuestTurninReport(player.name, quest_id, npc_name, npc_id, status,
                                 explanation, target, dialog, submitted, history,followup,evidence)

    def guard() -> None:
        if driver.emergency_stop_requested() or not driver.wow_is_foreground():
            raise LiveControlError('Escape or WoW lost foreground focus')

    def history(s: ClientTelemetry) -> bool | None:
        return dict(s.quest_completions).get(quest_id)

    def active(s: ClientTelemetry) -> bool:
        return any(q.quest_id == quest_id for q in s.quests)

    if history(state) is True:
        return report('already_turned_in', f'Completion history confirms quest {quest_id}')
    q = next((q for q in state.quests if q.quest_id == quest_id), None)
    if q is None:
        return report('quest_not_in_journal',
                      f'Quest {quest_id} not active; absence alone does not confirm turn-in')
    if q.title != expected_title:
        return report('quest_title_mismatch', f'Quest journal title does not match profile quest {quest_id}')
    if q.objectives and not q.complete:
        return report('objectives_incomplete', 'Quest objectives not all finished')
    last = state
    # The 3.3.5a client may omit BOTH quest ID and quest title on a QuestFrame
    # reward panel. Only an observed, unique, completed NPC menu selection (or
    # our own CompleteQuest call after a verified progress frame) can authorize
    # such a panel. An unidentified panel already open at invocation is NOT
    # evidence: close it and independently re-identify the quest first.
    selected_verified_menu = False
    requested_verified_completion = False

    def wait_for(pred: Callable[[ClientTelemetry], bool], *, opening=False) -> ClientTelemetry | None:
        nonlocal last
        found, last = wait_for_turnin_frame(pred, last=last, player=player, capture=capture,
            guard=guard, sleep=sleep, now=now, timeout=timeout, log=notify, opening=opening)
        return found

    def dialog_ok(s: ClientTelemetry, kind: str) -> bool:
        d = s.dialog
        if d is None or d.kind != kind or s.player.target_name != npc_name:
            return False
        # A different nonzero ID or different nonempty title overrides all
        # inferred identity, even following an otherwise verified click.
        if d.quest_id not in (0, quest_id) or d.title not in ('', expected_title):
            return False
        if d.quest_id == quest_id or d.title == expected_title:
            return True
        # ID=0 AND title='' is not evidence on its own. In this invocation,
        # require the exact verified active quest selection, or (for reward)
        # our own CompleteQuest after a separately verified progress panel.
        return (selected_verified_menu or
                (kind == 'reward' and requested_verified_completion))

    guard()
    if state.player.target_name != npc_name:
        notify(f'Targeting {npc_name} ({npc_id})')
        if not typed_twice(driver, capture, npc_name, wait_for, guard, notify, sleep):
            return report('npc_not_targeted', f'Cannot target {npc_name}; move closer')

    guard()
    if (last.dialog and last.dialog.kind in ('progress', 'reward') and
            last.dialog.quest_id == 0 and last.dialog.title == ''):
        # The user may be retrying with the reward panel still open from a
        # previous attempt. We cannot inherit evidence across process runs.
        # Close without claiming anything, then reopen and verify the menu.
        notify('Open quest panel has no ID/title; closing it to reverify '
               f'the exact quest through {npc_name} before any reward action')
        driver.chat('/click QuestFrameCloseButton')
        if wait_for(lambda s: s.dialog is not None and
                    s.dialog.kind in ('none', 'gossip', 'greeting')) is None:
            return report('dialog_reset_unverified',
                          'Could not close unidentified quest panel; '
                          'no reward attempted', target=True)

    guard()
    if not any(dialog_ok(last, kind) for kind in ('progress', 'reward')) and not \
            (last.dialog and last.dialog.kind in ('gossip', 'greeting')):
        notify(f'Interacting with {npc_name}')
        driver.interact()
        observed = wait_for(lambda s: s.dialog is not None and s.dialog.kind != 'none', opening=True)
        if observed is None:
            return report('npc_out_of_range', 'No dialog; NPC may not be within range', target=True)

    # A multi-quest NPC first opens a list of active quests, not the individual
    # progress/reward panel. Select by exact observed title and list index,
    # guessing index 1 or selecting an available/new quest.
    if last.dialog and last.dialog.kind in ('gossip', 'greeting'):
        source = last.dialog.kind
        matching = [option for option in last.quest_menu
                    if option.source == source and option.title == expected_title]
        if len(matching) != 1:
            offered = [(o.index, o.title, o.complete) for o in last.quest_menu]
            return report('quest_not_in_npc_menu',
                          f'Expected one active quest {expected_title!r}; '
                          f'observed {source} active quest entries {offered!r}', target=True)
        chosen = matching[0]
        if not chosen.complete:
            return report('quest_in_menu_not_complete',
                          f'NPC lists {expected_title!r} but not as complete; '
                          'selection and turn-in were not attempted', target=True)
        # Verify a second *fresh* telemetry frame: same character, target,
        # list index/title and completed status before any selection command.
        def same_menu(s: ClientTelemetry) -> bool:
            return (s.player.target_name == npc_name and s.dialog is not None and
                    s.dialog.kind == source and
                    any(o == chosen for o in s.quest_menu) and
                    len([o for o in s.quest_menu if o.title == expected_title]) == 1)
        if wait_for(same_menu) is None:
            return report('quest_menu_unverified',
                          'Active quest list changed before selection; no input sent', target=True)
        guard()
        # Prefer a verified real UI button: this executes the same OnClick
        # handler as a user clicking the listed quest. It avoids relying on a
        # direct SelectGossipActiveQuest call from an already-open chat box,
        # which did not advance the quest in the first live v0.17 trial.
        if chosen.ui_button is not None:
            frame = 'GossipTitleButton' if source == 'gossip' else 'QuestTitleButton'
            command = f'/click {frame}{chosen.ui_button}'
        else:
            # Backwards-compatible selection for an older addon with no
            # verified button mapping; never guess a GossipTitleButton number.
            api = 'SelectGossipActiveQuest' if source == 'gossip' else 'SelectActiveQuest'
            command = f'/run {api}({chosen.index})'
        notify(f'Choosing verified active quest {expected_title!r}: '
               f'{source} index {chosen.index}, action {command}')
        # The menu has been matched in two different frames, with the exact
        # title, completed state, button identity and stable player/target.
        # This is the causal evidence for a nameless QuestFrame response.
        selected_verified_menu = True
        driver.chat(command)
        selected = wait_for(lambda s: dialog_ok(s, 'progress') or dialog_ok(s, 'reward'))
        if selected is None:
            after = last.dialog
            observed = ('none' if after is None else
                        f'{after.kind} id={after.quest_id} title={after.title!r}')
            entries = [(o.index, o.title, o.complete, o.ui_button)
                       for o in last.quest_menu]
            return report('quest_selection_unverified',
                          f'Selection via {command} did not yield verified '
                          f'progress/reward. Last observed UI: {observed}; '
                          f'active entries: {entries!r}; no completion attempted', target=True)

    if dialog_ok(last, 'progress'):
        if wait_for(lambda s: dialog_ok(s, 'progress')) is None:
            return report('dialog_unverified', 'Quest progress panel not stable', target=True)
        notify(f'Verified {expected_title} progress panel; requesting completion')
        guard()
        requested_verified_completion = True
        driver.chat('/run CompleteQuest()')
        if wait_for(lambda s: dialog_ok(s, 'reward')) is None:
            return report('reward_not_open', 'CompleteQuest did not open reward panel',
                          target=True, dialog=True)
    elif not dialog_ok(last, 'reward'):
        description = (f'Observed {last.dialog.kind} {last.dialog.quest_id} '
                       f'title={last.dialog.title!r}') if last.dialog else 'No dialog'
        return report('dialog_unverified', description, target=True)

    # Check a second telemetry frame. This also verifies no menu or target swap.
    reward = wait_for(lambda s: dialog_ok(s, 'reward'))
    if reward is None:
        return report('reward_unverified', 'Reward panel did not remain stable', target=True)
    dialog = reward.dialog
    assert dialog is not None
    if dialog.required_money != 0 or dialog.reward_choices is None:
        return report('reward_requires_choice_or_unknown',
                      f'Reward choices={dialog.reward_choices}, required money={dialog.required_money}; '
                      'cannot safely submit reward', target=True, dialog=True)
    if not active(reward):
        return report('quest_missing_before_reward',
                      'Quest disappeared before reward submission', target=True, dialog=True)
    choice = 0
    # What was actually taken belongs in the completion record, not only in the
    # selection line above it: a run is audited from the completion line.
    reward_note = 'gold and experience only (no reward panel)'
    if dialog.reward_choices:
        selected = select_mage_reward(reward.reward_choices, dialog.reward_choices)
        vendor_fallback = selected is None
        if vendor_fallback:
            selected = select_vendor_reward(reward.reward_choices, dialog.reward_choices)
            if selected is None and reward.reward_choices:
                # GetItemInfo can populate its cache after the panel first opens.
                # Re-evaluate gear suitability as well as prices on fresh frames.
                expected_count = dialog.reward_choices
                def ready(s):
                    return (dialog_ok(s,'reward') and s.dialog.reward_choices==expected_count and
                            s.dialog.required_money==0 and active(s) and
                            (select_mage_reward(s.reward_choices,expected_count) is not None or
                             select_vendor_reward(s.reward_choices,expected_count) is not None))
                newer = wait_for(ready)
                if newer is not None:
                    reward = newer
                    dialog = newer.dialog
                    selected = select_mage_reward(reward.reward_choices,dialog.reward_choices)
                    vendor_fallback = selected is None
                    if vendor_fallback:
                        selected = select_vendor_reward(reward.reward_choices,dialog.reward_choices)
            if selected is None:
                offered = [(o.index,o.name,o.usable,o.equip_slot,o.item_level,o.vendor_price)
                           for o in reward.reward_choices]
                return report('reward_requires_choice_or_unknown',
                              f'No suitable Mage reward and vendor prices not fully verified: {offered!r}; '
                              'no reward submitted', target=True, dialog=True)
        # Require *two* fresh, matching frames of actual reward item identities
        # before choosing. A changed/missing option cannot carry authorization.
        # Inspect the *very next* fresh frame. Waiting until any later
        # matching frame could mistakenly accept a flickering option list.
        stable = wait_for(lambda s: True)
        if (stable is None or not dialog_ok(stable, 'reward') or
                stable.dialog.reward_choices != dialog.reward_choices or
                stable.dialog.required_money != 0 or
                stable.reward_choices != reward.reward_choices or
                not active(stable)):
            return report('reward_unverified',
                          'Reward option list changed or vanished before selection',
                          target=True, dialog=True)
        choice = selected.index
        price = getattr(selected, 'vendor_price', None)
        count = getattr(selected, 'quantity', None) or 1
        worth = (f", vendor value {price * count} copper"
                 if price is not None else '')
        reward_note = (f"{selected.name!r} (item {selected.item_id or 'unknown'}, "
                       f"equip {selected.equip_slot or 'unknown'}{worth})")
        if vendor_fallback:
            notify(f'No preferred Mage reward; choosing highest vendor value: '
                   f'{selected.name!r}, {selected.vendor_price * selected.quantity} copper '
                   f'(item {selected.item_id}, option {choice}/{dialog.reward_choices})')
        else:
            notify(f'Choosing verified Mage reward {selected.name!r} '
                   f'(item {selected.item_id or "unknown"}, option {choice}/'
                   f'{dialog.reward_choices}, equip {selected.equip_slot or "unknown"})')
    guard()
    if dialog.quest_id == 0 and not dialog.title:
        notify('Verified reward by fresh transition from the uniquely matched '
               f'{expected_title} selection (client omitted ID/title)')
    notify(f'Reward panel verified; submitting GetQuestReward({choice})')
    driver.chat(f'/run GetQuestReward({choice})')
    from wotlkbuddy.questing.quest_offers import matching_direct_offer
    from wotlkbuddy.questing.npc_followup import accept_followup, followup_profile
    catalog = getattr(driver, 'followup_catalog', None)
    def chained_evidence(s):
        # XP/level increase after the verified reward, journal removal,
        # and a new exact profile offer from the same NPC are independent
        # observations. Journal disappearance alone remains insufficient.
        gained = (s.player.level > reward.player.level or
                  (s.player.level == reward.player.level and
                   s.player_xp is not None and reward.player_xp is not None and
                   s.player_xp > reward.player_xp))
        if active(s) or not gained:
            return False
        unlocked = followup_profile(profile,catalog,s,npc_id,npc_name,quest_id)
        offer = matching_direct_offer(unlocked,s,npc_id,npc_name,(quest_id,))
        return bool(not active(s) and gained and offer and offer.quest_id!=quest_id)

    done = lambda s: not active(s) and (history(s) is True or chained_evidence(s))
    confirmed = wait_for(done) or reward_retry.again(done, last=lambda: last, wait_for=wait_for, dialog_ok=dialog_ok, active=active, driver=driver, choice=choice, notify=notify)
    if confirmed is not None:
        # Require another fresh matching frame when relying on the chain
        # instead of the authoritative server history.
        if history(confirmed) is not True:
            again=wait_for(lambda s: not active(s) and
                           (history(s) is True or chained_evidence(s)))
            if again is None:
                return report('completion_unverified','Chained reward evidence did not remain stable',
                              target=True,dialog=True,submitted=True)
            confirmed=again
        server_confirmed=history(confirmed) is True
        evidence='server_history' if server_confirmed else 'xp_and_verified_followup'
        notify(f'Quest {quest_id} completion verified by {evidence}; reward taken: '
               f'{XP.hand_in(reward, confirmed)}{reward_note}')
        unlocked = followup_profile(profile,catalog,confirmed,npc_id,npc_name,quest_id)
        followup = accept_followup(unlocked,confirmed,npc_id,npc_name,quest_id,
            capture=capture,driver=driver,sleep=sleep,now=now,log=notify)
        return report('turned_in', f'Quest {quest_id} confirmed by {evidence}; reward {reward_note}',
                      target=True, dialog=True, submitted=True, history=server_confirmed,
                      followup=followup,evidence=evidence)
    return report('completion_unverified',
                  'Reward submission attempted, but neither server history nor '
                  'XP/level gain plus verified follow-up was confirmed; no reward retry',
                  target=True, dialog=True, submitted=True)

