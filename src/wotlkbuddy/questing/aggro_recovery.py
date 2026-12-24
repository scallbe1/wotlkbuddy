"""Bounded live combat settlement before a continuous run abandons a phase."""
from time import monotonic, sleep as real_sleep
from wotlkbuddy.live.control import LiveControlError, CombatInterrupted, TargetInterrupted, SupplyInterrupted
from wotlkbuddy.live.faction_catalog import faction_of
from wotlkbuddy.questing.defense import verified_attacker

# A notification or a coffee cup can take the window for a moment. Identity
# problems are fatal; a focus blip mid-fight should not end a three hour run.
FOCUS_GRACE_SECONDS=1.5
# Four 100-degree turns sweep past a full circle: enough to bring an attacker
# into frame from any bearing without spinning in place forever.
LOOK_SWEEPS=4
# Half the health he carried into the loop is the point where standing and
# re-targeting stops being a plan: the escape ladder needs health to run on.
HEALTH_TREND_ABANDON=.5


class NpcInteractionInterrupted(LiveControlError):
    """Confirmed interaction-triggered combat resolved; refresh the journal."""


def guard_interaction_aggro(state, *, owner, driver, capture, log):
    """Combat takes precedence over the now-stale quest giver identity."""
    if (state.truncated or not owner or state.player.guid!=owner or state.player.dead
            or driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        raise LiveControlError('Unsafe player identity/focus during NPC interaction')
    if not state.player.in_combat:
        return
    log('Aggro began during verified NPC interaction; switching immediately to defensive combat')
    defend=getattr(driver,'on_aggro',None)
    if not callable(defend):
        raise LiveControlError('Aggro began during verified NPC interaction')
    defend(state)
    after=capture()
    if (after.truncated or after.player.guid!=owner or
            driver.emergency_stop_requested() or not driver.wow_is_foreground()):
        raise LiveControlError('Unsafe player identity/focus after NPC interaction combat')
    if after.player.dead or after.player.in_combat:
        raise LiveControlError('Aggro began during verified NPC interaction; combat unresolved or death')
    # Never resume an old quest panel, target GUID or AcceptQuest command.
    # The next phase reads the actual journal, including any kill credit.
    log('Interaction-triggered combat cleared; refreshing live quest journal before further dialogue')
    raise NpcInteractionInterrupted('NPC interaction combat cleared; refresh quest journal')


OUT_OF_REACH_TRIES = 2     # recoveries with the attacker beyond Fireball range before it is dropped


def drop_unreachable_target(state,driver,log):
    """Stop holding on to a target that stays beyond Fireball range.

    Live 20261221-010933, Beren's Peril: the planned kill, a Dalaran Protector
    47 yards off, never came, and the fight stayed fixed on it while the
    sheeped Apprentice sat in range: 16 recoveries, four times over, three
    minutes. Dropping it lets the defence take an attacker in reach.
    """
    target=state.combat_target
    log(f'{getattr(target,"entry_id","The target")} stays beyond Fireball range and is not coming; '
        'dropping it and fighting an attacker in reach')
    for name in ('engaged_target_guid','engaged_target_entry','linked_fight'):
        if getattr(driver,name,None) is not None:
            setattr(driver,name,None)
    chat=getattr(driver,'chat',None)
    if callable(chat):
        chat('/cleartarget')


def recoverable_aggro_error(exc):
    from wotlkbuddy.questing.hunt_telemetry import HuntSliceExpired
    from wotlkbuddy.questing.session_supervisor import SupervisedInterruption
    if isinstance(exc, (HuntSliceExpired,SupervisedInterruption,CombatInterrupted,TargetInterrupted,SupplyInterrupted)):
        return True
    text=str(exc)
    return any(marker in text for marker in (
        'Aggro began during verified NPC interaction',
        'Aggro persists but no exact living attacker could be verified',
        'Aggro unresolved before starting quest phase',
        'Combat or death present; navigation is not a combat routine',
        'Combat began during off-axis navigation; refusing alternate routing',
        'Defensive encounter did not clear combat',
        'Verified attacker is outside Fireball range',
        'Insufficient mana for defensive Fireball',
        'Supplies interrupted by verified combat',
        'Mage hotbar maintenance interrupted by combat',
        'Fireball is not verified on a digit-bound action button',
        'Proactive threat scan failed to restore safe live player/map state',
        'Aggro/combat detected; defensive handler unavailable or route fight budget exhausted',
        'Aggro/combat detected during encounter detour',
        'Aggro/combat detected during route retry',
        'Defensive fight cast limit reached',
        'Defensive cast did not complete',
        'Defensive combat telemetry stalled',
        'Target changed while casting',
        'Insufficient mana for another Fireball',
        'Cast did not complete within bounded observation',
        'Exceeded bounded Fireball casts on one target',
        'Two Fireballs failed to damage verified attacker',
        'Two casts without confirmed damage to verified attacker',
        'Two Fireballs did not damage an actively attacking mob',
        # A strafing/flying target can beat a stationary turn mid-fight;
        # the verified attacker still exists, so settle and reacquire.
        'Stationary turn did not face selected target',
        'Could not face verified target within stationary turn budget',
        'Unexpected movement during stationary turn',
    ))


def settle_aggro(*, initial, capture, driver, defend,
                 now=monotonic,sleep=real_sleep,log=lambda _:None,seconds=90,look=None):
    """Reacquire live aggressors or wait for combat/death to settle.

    Never turn a missing target into authorization to attack another creature.
    Death is an expected transition, not a telemetry failure. Other control
    errors, identity changes and lost focus are not recoverable.
    """
    guid=initial.player.guid
    def focused():
        waited=0.
        while not driver.wow_is_foreground():
            if driver.emergency_stop_requested() or waited>=FOCUS_GRACE_SECONDS:
                return False
            sleep(.5)
            waited+=.5
        return not driver.emergency_stop_requested()

    def guard(s):
        if (not guid or s.truncated or s.player.guid!=guid or
                s.resources is None or s.resources.class_token.upper()!='MAGE' or
                faction_of(s.resources.race_token) is None or
                driver.emergency_stop_requested() or not focused()):
            raise LiveControlError('Aggro recovery interrupted by identity, telemetry, Escape or focus')
    state=initial
    entered=state.player.health
    sweeps=far=0
    deadline=now()+seconds
    for attempt in range(16):
        guard(state)
        if state.player.dead or not state.player.in_combat:
            return state
        if now()>=deadline:
            break
        log(f'Unresolved aggro recovery {attempt+1}/16: HP {state.player.health}/{state.player.max_health}, '
            f'mana {state.resources.mana}/{state.resources.max_mana}; reacquiring verified attacker')
        known=False
        try:
            state=defend(state)
        except LiveControlError as exc:
            # The defender's living-state guard can fire on a fatal hit.
            # Reobserve before deciding whether to retry or propagate.
            state=capture()
            guard(state)
            if state.player.dead or not state.player.in_combat:
                return state
            if not recoverable_aggro_error(exc):
                raise
            log(f'Attacker not yet resolved: {exc}')
            far=far+1 if 'outside Fireball range' in str(exc) else 0
            if far==OUT_OF_REACH_TRIES and state.player.health>=entered:
                drop_unreachable_target(state,driver,log)
            # The enemy he has targeted and that is hitting him is not lost:
            # live 20261224-165926 he turned 99 degrees from Citizen Wilkes
            # (138 health left) and was killed.
            foe=getattr(state,'combat_target',None)
            known=getattr(foe,'fireball_in_range',None) is True and verified_attacker(state)
            if callable(look) and not known and sweeps<LOOK_SWEEPS and state.player.health<entered:
                # Health is below where recovery began and the attacker is not on
                # screen, where every defensive path would have to find it. Track
                # the trend across the whole recovery: a bite can land in the wait
                # after this re-capture, which hid the damage on all nine attempts
                # of one death (317/317 down to 14/317 with 786/786 mana).
                try:
                    state=look(state)
                except LiveControlError as turn_exc:
                    log(f'Look-around skipped: {turn_exc}')
                else:
                    sweeps+=1
            if (sweeps>=LOOK_SWEEPS or not callable(look)) and \
                    state.player.health<=HEALTH_TREND_ABANDON*entered:
                # Nothing to hit and half his health gone since this loop began.
                # Live Arlan 20261216-181214 lost six of eleven deaths inside this
                # loop -- attempts logged at 44/117, 23/117 and 1/117 with full
                # mana -- while the survival ladder waited outside for a turn.
                log(f'Aggro recovery abandoned at {state.player.health}/'
                    f'{state.player.max_health} (from {entered}) with the attacker '
                    'unresolved; leaving it to the survival ladder')
                return state
        guard(state)
        if state.player.dead or not state.player.in_combat:
            return state
        for _ in range(1 if known else 4):
            if now()>=deadline:
                break
            sleep(.5)
            state=capture()
            guard(state)
            if state.player.dead or not state.player.in_combat:
                return state
    raise LiveControlError('Aggro recovery budget exhausted; no safe combat resolution or verified death')
