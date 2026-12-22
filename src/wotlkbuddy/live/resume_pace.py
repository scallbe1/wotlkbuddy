"""How long he stands after a fight before moving again, and on what.

The operator (20261220): 'this takes too long' about five seconds between the last
Fire Blast and walking on after a one-Worg fight. The steps after a fight
are timed here and the first movement key afterwards logs the breakdown,
so the next slow resume names its cause instead of being guessed at.
"""
from time import monotonic

RESUME_NOTE_SECONDS = 1.5
_state = {'ended': None, 'steps': {}}


def fight_over(now=monotonic):
    _state['ended'] = now()
    _state['steps'] = {}


def fight_over_if_clear(state):
    if not state.player.in_combat:
        fight_over()
    return state


def timed(name, step, now=monotonic):
    def run(*args, **kwargs):
        start = now()
        try:
            return step(*args, **kwargs)
        finally:
            if _state['ended'] is not None:
                _state['steps'][name] = _state['steps'].get(name, 0.) + now() - start
    return run


def moving_again(log, now=monotonic):
    ended = _state['ended']
    if ended is None:
        return
    _state['ended'] = None
    gap = now() - ended
    if gap < RESUME_NOTE_SECONDS:
        return
    steps = sorted(((v, k) for k, v in _state['steps'].items() if v >= .05), reverse=True)
    other = gap - sum(v for v, _ in steps)
    parts = [f'{k} {v:.1f}s' for v, k in steps] + ([f'other {other:.1f}s'] if other >= .05 else [])
    log(f'Moving again {gap:.1f}s after the fight ended: ' + ', '.join(parts))
