"""The addon's professions row (PR): skills, recipes, herbs, vials and potions."""
from dataclasses import replace
from functools import wraps

from wotlkbuddy.professions.catalog import ROW_ITEMS, Professions


def parse_row(line):
    """The row, or None: a bad one only means no herbs and no brewing this frame."""
    parts = line.split('\t')
    try:
        values = list(map(int, parts[1:]))
    except ValueError:
        return None
    if len(values) != 7+len(ROW_ITEMS):
        return None
    herb, herb_cap, alchemy, alchemy_cap, free, opened, recipes, *counts = values
    if (not 0 <= herb <= 600 or not 0 <= alchemy <= 600 or not 0 <= herb_cap <= 450
            or not 0 <= alchemy_cap <= 450 or not -1 <= free <= 2 or opened not in (0, 1)
            or not -1 <= recipes < 16 or any(not 0 <= n <= 10000 for n in counts)):
        return None
    return Professions(herb, herb_cap, alchemy, alchemy_cap, free, bool(opened), recipes,
                       dict(zip(ROW_ITEMS, counts)))


def with_professions(decode):
    @wraps(decode)
    def wrapped(data, sequence):
        lines = data.splitlines(keepends=True)
        rows = [line for line in lines if line.startswith(b'PR\t')]
        if not rows:
            return decode(data, sequence)
        state = decode(b''.join(line for line in lines if not line.startswith(b'PR\t')), sequence)
        return replace(state, professions=parse_row(rows[0].decode('utf-8', 'replace').rstrip('\r\n')))
    return wrapped
