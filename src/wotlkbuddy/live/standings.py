"""His real standing with each faction, as the reputation window shows it.

The addon sends one faction after another (RS: name, standing 1 Hated to 8 Exalted), round
and round. The game's tables only say how a race starts out. The operator, 20261227,
after the guards of Ratchet were taken for enemies: read the standings instead.
"""
from functools import wraps

HOSTILE, FRIENDLY = 2, 5        # attacks him from here down; on his side from here up
_OWNER = [None]
_KNOWN = {}


def standing(name):
    """1 to 8, or None for a faction he has not met (or one under a closed heading)."""
    return _KNOWN.get(name)


def known():
    return dict(_KNOWN)


def forget():
    _OWNER[0] = None
    _KNOWN.clear()


def note(owner, name, value):
    if owner != _OWNER[0]:
        forget()
        _OWNER[0] = owner
    before = _KNOWN.get(name)
    _KNOWN[name] = value
    if before != value:
        from wotlkbuddy.navigation.crowd_model import hostile_template
        hostile_template.cache_clear()


def parse_row(line):
    """(name, standing), or None: a bad row only means the last good one stays."""
    parts = line.split('\t')
    if len(parts) != 3 or not parts[1].strip() or parts[2] not in tuple('12345678'):
        return None
    return parts[1].strip(), int(parts[2])


def with_standings(decode):
    @wraps(decode)
    def wrapped(data, sequence):
        lines = data.splitlines(keepends=True)
        rows = [line for line in lines if line.startswith(b'RS\t')]
        if not rows:
            return decode(data, sequence)
        state = decode(b''.join(line for line in lines if not line.startswith(b'RS\t')), sequence)
        row = parse_row(rows[0].decode('utf-8', 'replace').rstrip('\r\n'))
        if row and state.player.guid:
            note(state.player.guid, *row)
        return state
    return wrapped
