"""Continuous supervision of a verified character, independent of quest actions."""
from enum import Enum

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.capture import TransientFrameUnavailable
from wotlkbuddy.live.world_position import WorldPositionError


class RecoveryAction(Enum):
    RETRY = 'retry'
    DEFEND = 'defend'
    CORPSE = 'corpse'
    WAIT = 'wait'


class SupervisedInterruption(LiveControlError):
    """A same-character interruption to be routed by fresh life/combat state."""


class SessionIdentityChanged(LiveControlError):
    """Never resume input on a different character."""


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


def observe_owner(*,identity,capture,keyboard,expired,sleep,attempts=20):
    """Wait without sending input; every returned frame is checked afresh."""
    owner=identity.get('guid')
    if not owner:
        raise LiveControlError('No verified session character')
    for _ in range(attempts):
        if keyboard.emergency_stop_requested():
            raise LiveControlError('Escape pressed; continuous session stopped')
        if expired():
            return None
        if keyboard.wow_is_foreground():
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
    message=str(exc).lower()
    return ('escape pressed' in message and 'or ' not in message
            or isinstance(exc,SessionIdentityChanged))


def supervise_interruption(session,exc,cycle,*,capture,keyboard,sleep):
    """Retry from live state; do not replay an uncertain input."""
    if explicit_stop(exc):
        raise exc
    state=observe_owner(identity=session.identity,capture=capture,keyboard=keyboard,
                        expired=session.time_expired,sleep=sleep)
    action=recovery_action(state)
    if action in (RecoveryAction.DEFEND,RecoveryAction.CORPSE):
        try:
            session.recover_phase(SupervisedInterruption(str(exc)),cycle)
        except (LiveControlError,TransientFrameUnavailable,WorldPositionError) as nested:
            if explicit_stop(nested) or keyboard.emergency_stop_requested():
                raise
            # Recovery itself may fail. Observe again next cycle, never
            # assume combat cleared or a resurrection succeeded.
            session.steps.append({'cycle':cycle,'action':'recovery_retry','reason':str(nested)})
            sleep(1.)
    else:
        session.steps.append({'cycle':cycle,'action':action.value,'reason':str(exc)})
        if action is RecoveryAction.RETRY:
            sleep(1.)
    return None
