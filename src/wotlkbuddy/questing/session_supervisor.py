"""Continuous supervision of a verified character, independent of quest actions."""
from enum import Enum

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.capture import TransientFrameUnavailable
from wotlkbuddy.live.frame_stall import TelemetryStalled, hold_for_frame
from wotlkbuddy.live.frame_stall import tracker as frame_tracker
from wotlkbuddy.live.world_position import WorldPositionError


class RecoveryAction(Enum):
    RETRY = 'retry'
    DEFEND = 'defend'
    CORPSE = 'corpse'
    WAIT = 'wait'


class SupervisedInterruption(LiveControlError):
    """A same-character interruption to be routed by fresh life/combat state."""


class SessionFocusLost(LiveControlError):
    """A live session may not resume input after losing WoW focus."""


class SessionIdentityChanged(LiveControlError):
    """Never resume input on a different character."""


class SessionTelemetryFrozen(LiveControlError):
    """The painted frame stopped for longer than the run will wait standing still.

    Restarting quest cycles cannot fix a screen that is not updating, and one
    live run spent 59 of its 80 cycles doing exactly that.
    """


def bind_session_owner(identity, state):
    if identity is None:
        return
    if state.truncated or not state.player.guid:
        raise LiveControlError('Session identity requires complete telemetry')
    owner=identity.setdefault('guid',state.player.guid)
    if state.player.guid!=owner:
        raise SessionIdentityChanged('Continuous session character GUID changed')


def recovery_action(state):
    if state is None:
        return RecoveryAction.WAIT
    if state.player.dead:
        return RecoveryAction.CORPSE
    if state.player.in_combat:
        return RecoveryAction.DEFEND
    return RecoveryAction.RETRY


def observe_owner(*,identity,capture,keyboard,expired,sleep,attempts=20,stop_on_focus_loss=False):
    """Wait without sending input; every returned frame is checked afresh."""
    owner=identity.get('guid')
    if not owner:
        raise LiveControlError('No verified session character')
    for _ in range(attempts):
        if keyboard.emergency_stop_requested():
            raise LiveControlError('Escape pressed; continuous session stopped')
        if expired():
            return None
        foreground=keyboard.wow_is_foreground()
        if stop_on_focus_loss and not foreground:
            raise SessionFocusLost('WoW lost foreground; continuous session stopped')
        if foreground:
            try:
                state=capture()
            except (TransientFrameUnavailable,WorldPositionError):
                state=None
            if state is not None and not state.truncated:
                if state.player.guid!=owner:
                    raise SessionIdentityChanged('Continuous session character GUID changed')
                return state
        sleep(1.)
    return None


def explicit_stop(exc):
    """Legacy input guards can report Escape after the physical key is released."""
    from wotlkbuddy.questing.ghost_staging import GhostRouteExhausted
    message=str(exc).lower()
    return ('escape pressed' in message and 'or ' not in message
            or isinstance(exc,(SessionIdentityChanged,SessionFocusLost,
                               SessionTelemetryFrozen,GhostRouteExhausted)))


def supervise_interruption(session,exc,cycle,*,capture,keyboard,sleep):
    """Retry from live state; do not replay an uncertain input."""
    if explicit_stop(exc):
        raise exc
    if isinstance(exc,TelemetryStalled):
        # The screen, not the plan, is the problem. Waiting here costs one
        # interruption; restarting the cycle used to cost it again every 8s.
        getattr(session,'revive_addon',lambda: None)()
        hold_for_frame(capture=capture, tracker=frame_tracker(), sleep=sleep, stop=keyboard.emergency_stop_requested)
    state=observe_owner(identity=session.identity,capture=capture,keyboard=keyboard,
                        expired=lambda:False,sleep=sleep,stop_on_focus_loss=True)
    action=recovery_action(state)
    if action in (RecoveryAction.DEFEND,RecoveryAction.CORPSE):
        try:
            session.recover_phase(SupervisedInterruption(str(exc)),cycle)
        except (LiveControlError,TransientFrameUnavailable,WorldPositionError) as nested:
            if explicit_stop(nested) or keyboard.emergency_stop_requested():
                raise
            # Recovery itself may fail. Observe again next cycle, never
            # assume combat cleared or a resurrection succeeded.
            from wotlkbuddy.live.console_log import log_console
            log_console(f'Recovery failed ({type(nested).__name__}): {nested}')
            session.steps.append({'cycle':cycle,'action':'recovery_retry','reason':str(nested)})
            sleep(1.)
    else:
        session.steps.append({'cycle':cycle,'action':action.value,'reason':str(exc)})
        if action is RecoveryAction.RETRY:
            sleep(1.)
    return None


def finish_active_combat(session,*,capture,keyboard,sleep):
    """A work budget stops new goals, never an already engaged character.

    At this boundary no quest, vendor or travel action may start. Reobserve
    after each bounded defense slice, including failures. A verified death
    or combat end permits shutdown; explicit stop/focus loss always wins.
    """
    if not session.identity.get('guid'):
        return
    while True:
        state=observe_owner(identity=session.identity,capture=capture,
            keyboard=keyboard,expired=lambda:False,sleep=sleep,stop_on_focus_loss=True)
        if state is None:
            continue
        if state.player.dead or not state.player.in_combat:
            return
        supervise_interruption(session,SupervisedInterruption('Work budget ended during active combat'),
                               session.args.max_cycles,capture=capture,keyboard=keyboard,sleep=sleep)
