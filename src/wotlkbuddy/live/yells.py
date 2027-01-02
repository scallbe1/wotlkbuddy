"""What creatures near him have cried out in the last five minutes.

A dying Kolkar cries 'Summon Verog!', and then Verog the Dervish stands at his tent for five minutes.
"""
from dataclasses import replace
from functools import wraps


def with_yells(decode):
    """Rows 'MY  seconds ago  who  what' of the addon -> state.yells, newest last."""
    @wraps(decode)
    def wrapped(data, sequence):
        lines = data.splitlines(keepends=True)
        rows = [line for line in lines if line.startswith(b'MY\t')]
        if not rows:
            return decode(data, sequence)
        yells = []
        for row in rows:
            parts = row.decode('utf-8', 'replace').rstrip('\r\n').split('\t')
            if len(parts) == 4 and parts[1].isdigit() and parts[2]:
                yells.append((int(parts[1]), parts[2], parts[3]))
        return replace(decode(b''.join(line for line in lines if not line.startswith(b'MY\t')), sequence),
                       yells=tuple(yells))
    return wrapped
