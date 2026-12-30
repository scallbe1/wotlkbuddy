"""Defensive Mage combat against an observed, live attacker only.

This is not a proximity grinder. A creature must be attackable, within
Fireball range, and have target-of-target GUID == our Mage GUID in the
updated addon. Fail closed when none of those observations is available.
"""
from __future__ import annotations

from time import monotonic, sleep as real_sleep
from typing import Callable

from wotlkbuddy.questing.combat import creature_entry_from_guid
from wotlkbuddy.combat.ground_fire import dodge, watch_cast, FireHit
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError, CombatInterrupted
from wotlkbuddy.combat.crowd_control import linked_focus, protected_control_target, fleeing_target, linked_target_authorized
from wotlkbuddy.combat.class_runtime import apply_tactics
from wotlkbuddy.combat.close_in import close_then_health
from wotlkbuddy.combat.find_attacker import find_attacker, leave_the_hidden_one
from wotlkbuddy.questing.attacker_diagnostics import observe_attacker_frames
from wotlkbuddy.questing.activity_priority_hud import priority_text
from wotlkbuddy.questing.ward import goes_for_ward, next_attacker

# Spells the rotation can select that resolve without a cast bar. They must
# not inherit the Fireball wait, which idles out the cast budget on a beat
# that is already over.
INSTANT_DEFENSIVE_SPELLS = frozenset({'Fire Blast', 'Frost Nova', 'Arcane Explosion'})


def verified_attacker(snapshot):
    t = snapshot.combat_target
    return bool(t and t.entry_id > 0 and t.attackable and not t.dead
                and t.health > 0 and t.attacks_player is True
                and creature_entry_from_guid(snapshot.player.target_guid)
                == t.entry_id)


OPENED_SECONDS = 20.


def note_opened(driver, guid):
    """He just cast at this enemy to start the fight."""
    from time import monotonic
    driver.opened_on = (guid, monotonic())


def opened_on(driver, guid):
    """The enemy he opened on is his fight while it is still running at him.

    Live 20261221-224123: seven keep fights stopped after the first hit with
    'no exact living attacker', because the enemy had not swung yet; he
    pressed /targetenemy instead of casting for 2-7 seconds each time.
    """
    from time import monotonic
    mark = getattr(driver, 'opened_on', None)
    return isinstance(mark, tuple) and mark[0] == guid and monotonic() - mark[1] <= OPENED_SECONDS


def proven_fight_attacker(snapshot, driver):
    """A mob that already damaged us this fight, even while it is not swinging.

    Our own Frost Nova root or a back-off step makes a real attacker stop hitting
    us for seconds. Requiring an attack in that same frame cost the whole 8-second
    root window, because focus reacquisition below casts nothing but /targetenemy.
    """
    proven = getattr(driver, '_encounter_attackers', None)
    target = snapshot.combat_target
    guid = snapshot.player.target_guid
    return bool(((proven and guid in proven) or opened_on(driver, guid) or goes_for_ward(guid)) and target is not None
                and target.entry_id > 0 and target.attackable
                and not target.dead and target.health > 0
                and creature_entry_from_guid(guid) == target.entry_id)


def still_authorized(state, guid, entry, driver):
    """Facing must preserve the same proven-attacker rule as acquisition."""
    return (state.player.target_guid == guid and not protected_control_target(state, driver)
            and (verified_attacker(state) or proven_fight_attacker(state, driver)
                 or fleeing_target(state, guid, entry) or linked_target_authorized(state, driver)))


def guard_defense(s: ClientTelemetry,guid,driver):
    if (s.truncated or s.player.guid != guid or s.player.dead or
            s.resources is None or
            s.resources.class_token.upper() != 'MAGE' or
            driver.emergency_stop_requested() or
            not driver.wow_is_foreground()):
        raise LiveControlError('Defense lost player identity, telemetry or input focus')
    # Low HP is a reason to finish the active encounter, not stop input.
    # Death, invalid telemetry, focus and bounded fight limits still stop.


# The addon writes a new frame this often (0.15 s before 20261220). The fight
# loops count frames, so this must match: at 0.05 s with the old value every
# loop ran three times faster, the attacker check gave up before the enemy
# reached him, and every travel fight broke off into aggro recovery (live
# 20261220-211022: 'Aggro persists but no exact living attacker').
PUBLISH_INTERVAL_SECONDS = .05


def fresh_defense(before: ClientTelemetry, delay: float=.15, *, guard, sleep, capture, driver) -> ClientTelemetry:
    """Return the next telemetry frame without paying the publish interval twice.

    `delay` is how long a new frame may take, not a wait we owe before looking:
    the addon repaints its encoded frame every PUBLISH_INTERVAL_SECONDS, so
    sleeping the whole interval first threw away a frame that had already
    landed and pushed every cast one interval later. Only the part of the wait
    beyond one interval is slept; the new-frame requirement is unchanged.
    """
    guard(before)
    sleep(max(0.0, delay - PUBLISH_INTERVAL_SECONDS))
    for _ in range(10):
        state=capture()
        guard(state)
        # Record observed deaths and combat-log events even if the
        # target is cleared or another attacker is acquired next frame.
        remember=getattr(driver,'remember_defeated',None)
        if callable(remember):
            remember(state)
        if state.sequence != before.sequence:
            return state
        sleep(.08)
    raise CombatInterrupted('Defensive combat telemetry stalled')


def observe_cast_bar(state, ability, *, fresh):
    """Sample until the client shows the cast we just issued.

    Pressing the key and the addon's next frame are not synchronized, so the
    first frame back can still predate the spell. Seeing the cast bar here buys
    an accurate remaining time for the completion poll instead of guessing a
    whole Fireball budget; the wait is bounded by two publish intervals.
    """
    if ability is None or ability.name in INSTANT_DEFENSIVE_SPELLS:
        return fresh(state, .05)
    sample = fresh(state, .05)
    for _ in range(2):
        if sample.current_cast_name == ability.name or not sample.player.in_combat:
            break
        sample = fresh(sample, .05)
    return sample


def locked_out(state, spell_name):
    """Seconds the school of this bolt stays locked after an interrupt, or 0.

    Neither bolt has a cooldown of its own: more than the global one is a lock.
    """
    if spell_name not in ('Frostbolt', 'Fireball'):
        return 0.
    left = max((a.cooldown_ms for a in getattr(state, 'action_spells', ()) if a.name == spell_name), default=0)
    return left/1000 if left > 1500 else 0.


def lock_noted(state, spell, log):
    """The operator 20261224: some of them lock Frost; use the other school. No miss then."""
    name = getattr(spell, 'name', spell)
    locked = locked_out(state, name)
    if locked:
        log(f'{name} interrupted: its school is locked for {locked:.0f}s; '
            f'{"Fireball" if name == "Frostbolt" else "Frostbolt"} until then')
    return bool(locked)


def acquire_defensive_focus(state,*,driver,fresh,log,max_acquire,target_guid,target_entry):
    from wotlkbuddy.combat.controlled_recovery import recover_controlled
    state=leave_the_hidden_one(state,driver=driver,fresh=fresh,log=log,hidden=hidden)
    for attempt in range(max_acquire+1):
        if not state.player.in_combat:
            return state,False
        state,controlled_focus=linked_focus(state,driver=driver,fresh=fresh,log=log)
        state,held=recover_controlled(state,driver=driver,fresh=fresh,log=log)
        if held:
            return state,False
        retained=(not controlled_focus and not protected_control_target(state,driver)
                  and not verified_attacker(state)
                  and proven_fight_attacker(state,driver))
        if retained:
            log(f'Defensive focus: keeping attacker {state.combat_target.entry_id}, '
                + ('which he opened on; it is on its way' if opened_on(driver, state.player.target_guid) else
                   'which damaged us earlier this fight; it is rooted or out of reach this frame'))
        if (controlled_focus or retained or (not protected_control_target(state,driver) and
                (verified_attacker(state) or fleeing_target(state,target_guid,target_entry)))):
            from wotlkbuddy.questing.emergency_disengage import disengage_if_overmatched
            state,escaping=disengage_if_overmatched(state,driver=driver,fresh=fresh,log=log)
            return state,not escaping
        if attempt==max_acquire:
            raise CombatInterrupted('Aggro persists but no exact living attacker could be verified')
        state,found=next_attacker(state,driver=driver,fresh=fresh,log=log)     # of the one he escorts
        if not found:
            state,found=find_attacker(state,driver=driver,fresh=fresh,log=log)
        if not found:
            driver.chat('/targetenemy')
            state=fresh(state)


def wand_equipped(state):
    """A wand worn in the ranged slot (18): Shoot instead of a staff swing."""
    return any(item.inventory_slot == 18 for item in getattr(state, 'equipped_armor', ()))


def readiness_delay(state):
    """Poll near-ready actions on their observed cooldown rather than a fixed wait."""
    cooldowns=[a.cooldown_ms for a in state.action_spells
               if a.usable and 0<a.cooldown_ms<=650]
    return max(.06,min(cooldowns)/1000) if cooldowns else .65


def _can_continue_defense(state, target_guid, driver):
    from wotlkbuddy.combat.area_burst import spent
    return (not spent(driver) and state.player.target_guid == target_guid and state.player.in_combat
            and not protected_control_target(state, driver))


def await_ready_spell(state, *, driver, fresh, log, target_guid,
                      readiness_waits, melee_target):
    """Wait out a cooldown without stalling the fight or losing the target."""
    readiness_waits += 1
    if readiness_waits == 1 or readiness_waits % 4 == 0:
        log(f'Defensive spell readiness: HP {state.player.health}/{state.player.max_health}, '
            f'mana {state.resources.mana}/{state.resources.max_mana}; bar page {getattr(state, "actionbar_page", None)}; '
            f'actions {[(a.name, a.usable, a.cooldown_ms, a.in_range) for a in state.action_spells]}')
    if (getattr(state, 'actionbar_page', None) or 1) != 1:
        # Live 20261226-180452: back in the window mid-fight, twenty seconds without a spell on the bar.
        log(f'The action bar is on page {state.actionbar_page}; turning it back to page 1, where his spells are')
        driver.chat('/changeactionbar 1')
    # A verified living aggressor is the only permissible melee
    # target; StartAttack never moves toward it.
    if (not (state.current_cast_remaining_ms or state.fireball_cast_remaining_ms or 0)
            and melee_target != target_guid and readiness_waits >= 3):
        if verified_attacker(state):
            if wand_equipped(state):
                shoot=getattr(driver,'shoot_wand',None)
                shoot() if callable(shoot) else driver.chat('/cast Shoot')
                log('No ready damage spell; shooting the wand at the verified aggressor')
            else:
                driver.chat('/startattack')
                log('No ready damage spell; enabling staff autoattack against verified aggressor')
            melee_target = target_guid
    return fresh(state, readiness_delay(state)), readiness_waits, melee_target


def confirm_fight_state(state, *, driver, log, target_guid, target_entry):
    """Read what the last cast did to the fight without idling for it.

    Returns (state, combat_ended, target_gone). The damage comparison is
    deliberately not here: `settle_previous_cast` makes it on the next decision,
    when a fresh frame has arrived anyway.
    """
    new = state.combat_target
    if (state.player.target_guid == target_guid and new and new.dead):
        remember = getattr(driver, 'remember_defeated', None)
        if callable(remember):
            remember(state)
    if not state.player.in_combat:
        log('Incoming combat ended; verified Mage is safe to resume')
        return state, True, False
    if (state.player.target_guid != target_guid or new is None
            or new.entry_id != target_entry or new.dead or new.health == 0):
        return state, False, True
    return state, False, False


def back_on_wounded(state, *, driver, fresh, log, guid, entry):
    """Lost the target mid-fight while it still lives: get it back, not a fresh one.

    Live 20261218-205950: a Rotting Ancestor was at 106 of 222 when the
    target frame dropped; reacquisition took the fresh Cracked Skull Soldier
    beside it, the Ancestor's damage was wasted and he died with it at 100.
    /targetlasttarget returns to the one he was hurting. A killed target, a
    polymorphed escort, or anything else he did not have before is left to
    the ordinary reacquisition.
    """
    target = state.combat_target
    if (guid is None or not state.player.in_combat
            or (state.player.target_guid == guid and target is not None and target.dead)):
        return state
    driver.chat('/targetlasttarget')
    state = fresh(state)
    target = state.combat_target
    if (state.player.target_guid == guid and target is not None and target.entry_id == entry
            and not target.dead and target.health > 0
            and not protected_control_target(state, driver)):
        log(f'Defensive focus: back on {entry} {guid} (HP {target.health}), the attacker he was '
            'already hurting; not switching to a fresh one')
        return state
    return state


def regain_or_release(state, driver, fresh, log, guid, entry):
    """(state, guid to keep fighting): the wounded target back, or None to reacquire."""
    state = back_on_wounded(state, driver=driver, fresh=fresh, log=log, guid=guid, entry=entry)
    if state.player.target_guid == guid:
        return state, guid
    log('Attacker defeated or target changed; combat persists, reacquiring')
    return state, None


def bolt_in_flight(flying, state, target_guid):
    """Least damage of the last bolt if it has not landed yet, else 0."""
    from wotlkbuddy.combat.runtime import SPELL_MIN_DAMAGE
    if flying is None or state.combat_target is None:
        return 0
    guid, hp_before, spell_id = flying
    if guid != target_guid or state.combat_target.health != hp_before:
        return 0
    return SPELL_MIN_DAMAGE.get(spell_id, 0)


def chain_behind_bolt(state, ability, before_hp, target_guid, *, cast, log):
    """Fire Blast the moment a bolt is released, when bolt plus blast kill.

    The chain was only checked on the next decision, after focus, wards,
    tactics and facing had each taken a frame; at fighting range the bolt had
    landed by then, so 'in flight' was never seen (live 20261217-234833: a
    Fireball released at 70 HP, at least 53 + 24 -- no Fire Blast followed).
    """
    from wotlkbuddy.combat.runtime import SPELL_MIN_DAMAGE, selected_action
    incoming = SPELL_MIN_DAMAGE.get(getattr(ability, 'spell_id', 0), 0)
    target = state.combat_target
    if (not incoming or target is None or not state.player.in_combat or state.player.dead
            or state.player.target_guid != target_guid or target.health != before_hp):
        return False
    notes = []
    chosen = selected_action(state, incoming=incoming, defending=True, log=notes.append)
    if (chosen is None or chosen.name != 'Fire Blast' or not callable(cast)
            or not any('chained behind' in n for n in notes)):
        return False
    for note in notes:
        log(note)
    cast(state, chosen.spell_id)
    log(f'Defensive Fire Blast via verified action key {chosen.key}')
    return True


def settle_late_hit(state,pending,misses,fresh):
    """Allow a final projectile to land before interrupting the entire route."""
    guid,entry,hp,_=pending
    for _ in range(5 if misses else 0):
        target=state.combat_target
        if (not state.player.in_combat or state.player.target_guid!=guid or
                not target or target.entry_id!=entry or target.dead or target.health<hp):
            break
        state=fresh(state,.2)
    return state


def settle_previous_cast(state, pending, no_damage, *, log):
    """Confirm the last cast's damage from the frame we already needed.

    Waiting here for a projectile to land was the largest single gap between
    casts, and reading too early produced false 'no damage' readings. Comparing
    on the next decision costs no time and observes a settled target.
    """
    if pending is None:
        return no_damage
    check_guid, check_entry, hp_before, spell_name = pending
    checked = state.combat_target
    if not (state.player.target_guid == check_guid and checked is not None
            and checked.entry_id == check_entry and not checked.dead):
        return no_damage
    if checked.health < hp_before:
        log(f'Defensive {spell_name}: observed target HP {hp_before}->{checked.health}')
        return 0
    if lock_noted(state, spell_name, log):
        return no_damage
    blocked = blocked_cast(state, check_guid)
    if blocked and OUT_OF_SIGHT in blocked.lower():
        # Live 20261222-174555: two such casts ended the whole keep trip twice
        # with one Rot Hide on him and the target still coming round a corner.
        _unseen[check_guid] = monotonic()
    if blocked:
        log(f'Defensive {spell_name}: did not go off ("{blocked}"); not counted as a miss, '
            'casting again when he can')
        return no_damage
    no_damage += 1
    # A healer heals the damage back between two reads: live 20261218-204542
    # aborted on a Scarlet Friar after two 'no damage' casts, lost the target
    # and Tabbed around while she and a Neophyte beat him down.
    from wotlkbuddy.combat.mob_roles import is_healer
    limit = 4 if is_healer(check_entry) else 2
    if no_damage < limit and limit > 2:
        log(f'Defensive {spell_name}: no net damage on a healer ({hp_before}->{checked.health}); '
            'she healed it back, keeping the target')
    if no_damage >= limit and verified_attacker(state):
        # Live 20261224-165926: Citizen Wilkes had 138 health left when two
        # 'misses' (both hit a moment later) ended the fight and he turned away.
        log(f'Defensive {spell_name}: no damage seen from {no_damage} casts, but it is hitting him; '
            'fighting on')
        if OUT_OF_SIGHT in standing_error(state):
            _unseen[check_guid] = monotonic()       # the client does not repeat the same error
        return 0
    if no_damage >= limit:
        error = getattr(state, 'ui_error', None)
        said = (f'; last client error: "{error[2]}"' if isinstance(error, tuple) and len(error) == 3
                and error[2] else '')
        raise CombatInterrupted(
            f'Two casts without confirmed damage to verified attacker (last {spell_name}){said}; '
            'aborting rather than casting indefinitely')
    return no_damage


def seen_attackers(driver):
    """Every fight's record of verified attackers, made on first use.

    Only the normal fight entry made _encounter_attackers; an aggro-recovery
    fight had no record, so a third Dalaran Apprentice verified mid-fight was
    forgotten and the mage turned on the caged escort while it was killed.
    Kept apart from _encounter_attackers, whose absence must fail closed.
    Cleared when combat ends (class_runtime.finish_exchange).
    """
    record=getattr(driver,'_seen_attackers',None)
    if record is None:
        record=set()
        try:
            driver._seen_attackers=record
        except AttributeError:
            pass
    return record


PACE_NOTE_SECONDS = .7   # the operator restarts within 0.2-0.5 s of a cast ending
_cast_ended = {}
_beat_steps = {}         # seconds spent in each decision step since the last cast ended


def timed(name, step):
    """`step`, with the time it takes added to this beat's breakdown."""
    def run(*args, **kwargs):
        start = monotonic()
        try:
            return step(*args, **kwargs)
        finally:
            _beat_steps[name] = _beat_steps.get(name, 0.) + monotonic() - start
    return run


def note_cast_pace(state, ability, log, *, now):
    """Say when the gap from the last cast ending to this one was long.

    The operator: compare how fast I cast. Demo 20261219-222115 restarts Frostbolt
    0.2-0.5 s after each one ends; the bot's gaps were 0.6-1.0 s. This names
    the gap so a slow step between casts shows up in the log.
    """
    ended = _cast_ended.get(state.player.guid)
    if ended is None or log is None or ability is None:
        return
    gap = now() - ended
    # Longer than four seconds is a walk between two fights, unless the steps account for it.
    if PACE_NOTE_SECONDS <= gap and (gap <= 4. or sum(_beat_steps.values()) > .5*gap):
        slow = sorted(((v, k) for k, v in _beat_steps.items() if v >= .05), reverse=True)[:4]
        detail = (': ' + ', '.join(f'{k} {v:.1f}s' for v, k in slow)) if slow else ''
        log(f'Cast pace: {gap:.1f}s from the last cast ending to this {ability.name} '
            f'(the operator takes 0.2-0.5s){detail}')


# Client errors for a cast the game refused or cut short because of what was
# done TO him. Live 20261220-122215: a Hand of Ravenclaw stunned him, four
# casts answered "Can't do that while stunned", and the two-miss rule ended
# the trip and the quest attempt; at 9m18s an "Interrupted" Frostbolt did
# the same to Arugal's Folly.
OUT_OF_SIGHT = 'line of sight'
_unseen = {}                  # target GUID -> when a cast at it last failed for sight


def hidden(guid, within=4.):
    """A cast at it was refused for sight in the last seconds."""
    return monotonic() - _unseen.get(guid, -99.) <= within


BLOCKING_ERRORS = (OUT_OF_SIGHT, 'while stunned', 'interrupted', 'while silenced', 'while fleeing',
                   'while confused', 'while pacified', 'while horrified', 'can\'t do that while')
MAX_BLOCKED_IN_A_ROW = 8      # then misses count again: something else is wrong
_error_before = {}            # player GUID -> client error sequence when the cast was sent
_blocked_run = {}             # target GUID -> blocked casts in a row
_blocked_since = {}           # player GUID -> when the standing blocking error appeared
STUN_SECONDS = 6.             # the longest stun or interrupt lockout an error stands for


def standing_error(state):
    error = getattr(state, 'ui_error', None)
    return str(error[2]).lower() if isinstance(error, tuple) and len(error) == 3 else ''


def refused_at_once(state):
    """The client has just said it has no line to the target: there is no cast to wait for."""
    return (OUT_OF_SIGHT in standing_error(state)
            and state.ui_error[0] != _error_before.get(getattr(state.player, 'guid', None)))


def blocked_cast(state, target_guid, now=monotonic):
    """The client error naming why the last cast never landed, or None."""
    error = getattr(state, 'ui_error', None)
    owner = getattr(state.player, 'guid', None)
    before = _error_before.get(owner)
    message = str(error[2]) if isinstance(error, tuple) and len(error) == 3 else ''
    if not any(text in message.lower() for text in BLOCKING_ERRORS):
        _blocked_run.pop(target_guid, None)
        return None
    # The game does not repeat an identical error for every key press during
    # one stun (live 20261220-211022: one 'while stunned' error, then two
    # more Fire Blasts counted as misses). The same error still stands for
    # the rest of a stun's few seconds.
    if error[0] == before and now() - _blocked_since.get(owner, -99.) > STUN_SECONDS:
        _blocked_run.pop(target_guid, None)
        return None
    if error[0] != before:
        _blocked_since[owner] = now()
    _error_before[owner] = error[0]
    run = _blocked_run.get(target_guid, 0) + 1
    _blocked_run[target_guid] = run
    return message if run <= MAX_BLOCKED_IN_A_ROW else None


def wait_for_defensive_cast(state, ability, target_guid, *, fresh, log=None, now=monotonic):
    error = getattr(state, 'ui_error', None)
    _error_before[state.player.guid] = error[0] if isinstance(error, tuple) and len(error) == 3 else None
    note_cast_pace(state, ability, log, now=now)
    try:
        return _wait_for_defensive_cast(state, ability, target_guid, fresh=fresh)
    finally:
        _cast_ended[state.player.guid] = now()
        _beat_steps.clear()


def _wait_for_defensive_cast(state, ability, target_guid, *, fresh):
    mid=observe_cast_bar(state,ability,fresh=fresh)
    cast_ms=(mid.current_cast_remaining_ms
             if ability is not None and mid.current_cast_name==ability.name
             else mid.fireball_cast_remaining_ms)
    # An instant spell never reports a cast bar. Waiting the full Fireball
    # budget here idles between casts, so poll briefly and let the
    # cast-completion loop below decide when the next cast is legal.
    instant=(ability is not None
             and ability.name in INSTANT_DEFENSIVE_SPELLS) or refused_at_once(mid)
    wait=(min(2.6,max(.10,cast_ms/1000+.02))
          if cast_ms is not None else (.10 if instant else 2.1))
    state=fresh(mid,wait)
    for _pending in range(12):
        remaining = state.current_cast_remaining_ms or state.fireball_cast_remaining_ms or 0
        if remaining <= 0 or not state.player.in_combat or state.player.target_guid != target_guid:
            break
        state = fresh(state, min(.12, max(.05, remaining/1000.0)))
    else:
        raise CombatInterrupted('Defensive cast did not complete')
    return state


def legacy_fireball(state,driver):
    # Compatibility only for older test/legacy input adapters.
    if state.resources.mana<20:
        raise CombatInterrupted('Insufficient mana for defensive Fireball')
    cast=getattr(driver,'cast_fireball',None)
    if callable(cast):
        cast(state)
    else:
        driver.chat('/cast Fireball')


def verified_defensive_health(state):
    t = state.combat_target
    if t.fireball_in_range is not True:
        raise CombatInterrupted('Verified attacker is outside Fireball range; '
                               'unsafe combat pursuit is unavailable')
    if state.mage_buffs is None or state.mage_buffs.knows_fireball is not True:
        raise CombatInterrupted('Learned Fireball not verified during defense')
    return t.health


def defend_against_aggro(
    *, initial: ClientTelemetry, capture: Callable[[], ClientTelemetry],
    driver, log: Callable[[str], None] = lambda _: None,
    sleep: Callable[[float], None] = real_sleep,
    max_casts: int = 20, max_acquire: int = 8,
) -> ClientTelemetry:
    """Resolve a bounded encounter of verified aggressors before resuming."""
    if not 1 <= max_casts <= 20 or not 1 <= max_acquire <= 8:
        raise ValueError('Invalid defensive fight budgets')
    guid = initial.player.guid
    if (not guid or initial.truncated or initial.player.dead or
            initial.resources is None or
            initial.resources.class_token.upper() != 'MAGE'):
        raise LiveControlError('Living Mage telemetry required for defense')
    if not initial.player.in_combat:
        return initial
    log(priority_text('combat', detail='verified active combat; quest work suspended'))
    guard = lambda s: guard_defense(s,guid,driver)

    from functools import partial
    fresh=observe_attacker_frames(partial(fresh_defense,guard=guard,sleep=sleep,capture=capture,driver=driver),initial,log,encounter_attackers=getattr(driver,'_encounter_attackers',None),seen_attackers=seen_attackers(driver))

    from wotlkbuddy.combat.class_runtime import finish_exchange
    finish=partial(finish_exchange,driver=driver,fresh=fresh,log=log,
                   resume=lambda s:defend_against_aggro(initial=s,capture=capture,driver=driver,log=log,
                       sleep=sleep,max_casts=max_casts,max_acquire=max_acquire))
    state=initial
    guard(state)

    target_guid = getattr(driver,'engaged_target_guid',None)
    target_entry = getattr(driver,'engaged_target_entry',None)
    no_damage = 0
    critical_logged = False
    melee_target=None
    readiness_waits=0
    pending=flying=None
    from wotlkbuddy.combat.consumables import emergency_heal
    from wotlkbuddy.combat.wards import WardResponse
    wards = WardResponse()
    # Only issued casts count against max_casts. Readiness waits, focus
    # reacquisition, and unauthorized beats are bounded by their own larger
    # limit so a long global cooldown cannot end a winnable fight.
    casts_used = 0
    beats = 0
    max_beats = max_casts * 4 + 8
    while casts_used < max_casts and beats < max_beats:
        beats += 1
        guard(state)
        state, moved = timed('dodging',dodge)(state,driver=driver,fresh=fresh,log=log)
        if moved:
            pending = flying = None
            no_damage = 0
        state=timed('healing check',emergency_heal)(state,driver=driver,fresh=fresh,log=log)
        if not state.player.in_combat:
            log('Incoming combat cleared; navigation may resume')
            return finish(state)
        state,authorized=timed('target check',acquire_defensive_focus)(state,driver=driver,fresh=fresh,log=log,
            max_acquire=max_acquire,target_guid=target_guid,target_entry=target_entry)
        if not state.player.in_combat:
            return finish(state)
        if not authorized:
            continue
        if state.player.target_guid != target_guid:
            target_guid = state.player.target_guid
            target_entry = state.combat_target.entry_id
            no_damage = 0
            log(f'Defending against verified attacker {target_entry}, GUID {target_guid}')
        state, diverted = timed('wards',wards.respond)(state, driver=driver, fresh=fresh, log=log)
        if diverted:
            pending = flying = None
            no_damage = 0
            continue
        if pending is not None:
            state=timed('late hit',settle_late_hit)(state,pending,no_damage,fresh)
            if not state.player.in_combat or not still_authorized(state,target_guid,target_entry,driver):
                continue
            no_damage = settle_previous_cast(state, pending, no_damage, log=log)
            pending = None
        state=apply_tactics(state,reactive=True,driver=driver,fresh=fresh,log=log,sleep=sleep)
        if not _can_continue_defense(state, target_guid, driver):
            continue
        face = getattr(driver, 'face_combat_target', None)
        if callable(face):
            state = timed('facing',face)(state)
            guard(state)
            if not state.player.in_combat:
                return finish(state)
            if not still_authorized(state, target_guid, target_entry, driver):
                target_guid = None
                continue
        if state.player.health/max(1,state.player.max_health) < .25 and not critical_logged:
            log('Critical health: continuing verified defensive combat; rest after combat')
            critical_logged = True
        state, before_hp = timed('closing in',close_then_health)(state,driver=driver,fresh=fresh,log=log,sleep=sleep)
        from wotlkbuddy.combat.runtime import selected_action
        ability=timed('spell choice',selected_action)(state,log=log,incoming=bolt_in_flight(flying,state,target_guid),defending=True)
        cast_action=getattr(driver,'cast_action_spell',None)
        if callable(cast_action):
            if ability is None:
                state,readiness_waits,melee_target=await_ready_spell(
                    state,driver=driver,fresh=fresh,log=log,target_guid=target_guid,
                    readiness_waits=readiness_waits,melee_target=melee_target)
                continue
            readiness_waits=0
            cast_action(state,ability.spell_id)
            casts_used+=1
            log(f'Defensive {ability.name} via verified action key {ability.key}')
        else:
            legacy_fireball(state,driver)
            casts_used+=1
        try:
            state = wait_for_defensive_cast(state, ability, target_guid, fresh=watch_cast(fresh,driver,log), log=log)
        except FireHit as hit:
            state = hit.state
            continue
        state,ended,gone=confirm_fight_state(state,driver=driver,log=log,
            target_guid=target_guid,target_entry=target_entry)
        if ended:
            return finish(state)
        if gone:
            state, target_guid = regain_or_release(state, driver, fresh, log, target_guid, target_entry)
            continue
        # The projectile is not waited on: `settle_previous_cast` confirms it on
        # the next decision (no idle wait, no too-early 'no damage' readings).
        pending=(target_guid,target_entry,before_hp,ability.name if ability is not None else 'Fireball'); flying=(target_guid,before_hp,getattr(ability,'spell_id',0))
        if chain_behind_bolt(state,ability,before_hp,target_guid,cast=cast_action,log=log):
            casts_used+=1; pending=(target_guid,target_entry,before_hp,'Fire Blast'); flying=None
    raise CombatInterrupted('Defensive fight cast limit reached')
