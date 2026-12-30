"""Optional rows of the addon, independent of the core decoder: Recently Bandaged, a curse, spells without a button."""
from dataclasses import replace
from functools import wraps


# In the order of the addon's XS row: '-' not learned, 0 cooling down, 1 ready.
EXTRA_SPELLS=('Remove Curse','Mana Shield','Evocation','Fire Ward','Frost Ward','Conjure Mana Gem','Ice Armor','Ice Block')


def extra_spells(lines):
    """{spell he knows: ready}, or None from an addon that does not say."""
    row=next((line for line in lines if line.startswith(b'XS\t')),None)
    if row is None:
        return None
    return {spell:flag==b'1' for spell,flag in zip(EXTRA_SPELLS,row.split()[1:]) if flag!=b'-'}


def with_bandage_status(decode):
    @wraps(decode)
    def wrapped(data,sequence):
        lines=data.splitlines(keepends=True)
        status=[line for line in lines if line.startswith(b'BF\t')]
        core=b''.join(line for line in lines if not line.startswith((b'BF\t',b'CU\t',b'XS\t')))
        if not status:
            return decode(core,sequence)
        if len(status)!=1 or status[0].rstrip(b'\r\n') not in (b'BF\t0',b'BF\t1'):
            from wotlkbuddy.live.codec import TelemetryError
            raise TelemetryError('Invalid Recently Bandaged observation')
        curse=next((line[3:].decode('utf-8','replace').strip()[:44] for line in lines if line.startswith(b'CU\t')),None)
        return replace(decode(core,sequence),recently_bandaged=status[0].strip()==b'BF\t1',player_curse=curse,
                       extra_spells=extra_spells(lines))
    return wrapped
