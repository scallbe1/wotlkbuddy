"""The addon's row of loose quest items (QB): bag, slot, item, quantity and vendor price of each."""
from dataclasses import replace
from functools import wraps
from typing import NamedTuple


class Loose(NamedTuple):
    bag: int
    slot: int
    item: int
    quantity: int
    price: int


def parse_row(line):
    """The items, or None: a bad row only means nothing is put together or sold this frame."""
    try:
        items = tuple(Loose(*map(int, cell.split(':'))) for cell in line.split('\t')[1].split(',') if cell)
    except (ValueError, TypeError, IndexError):
        return None
    good = all(0 <= i.bag <= 4 and 1 <= i.slot <= 36 and i.item > 0 and i.quantity > 0 and i.price >= 0 for i in items)
    return items if good and len({i[:2] for i in items}) == len(items) else None


def with_quest_items(decode):
    @wraps(decode)
    def wrapped(data, sequence):
        lines = data.splitlines(keepends=True)
        rows = [line for line in lines if line.startswith(b'QB\t')]
        if not rows:
            return decode(data, sequence)
        state = decode(b''.join(line for line in lines if not line.startswith(b'QB\t')), sequence)
        return replace(state, quest_items=parse_row(rows[0].decode('utf-8', 'replace').rstrip('\r\n')))
    return wrapped
