"""Optional Recently Bandaged and curse observations, independent of the core decoder."""
from dataclasses import replace
from functools import wraps


def with_bandage_status(decode):
    @wraps(decode)
    def wrapped(data,sequence):
        lines=data.splitlines(keepends=True)
        status=[line for line in lines if line.startswith(b'BF\t')]
        if not status:
            return decode(data,sequence)
        if len(status)!=1 or status[0].rstrip(b'\r\n') not in (b'BF\t0',b'BF\t1'):
            from wotlkbuddy.live.codec import TelemetryError
            raise TelemetryError('Invalid Recently Bandaged observation')
        core=b''.join(line for line in lines if not line.startswith((b'BF\t',b'CU\t')))
        curse=next((line[3:].decode('utf-8','replace').strip()[:44] for line in lines if line.startswith(b'CU\t')),None)
        return replace(decode(core,sequence),recently_bandaged=status[0].strip()==b'BF\t1',player_curse=curse)
    return wrapped
