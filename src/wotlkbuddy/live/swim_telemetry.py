"""Optional 'SW 0|1' row: the client's IsSwimming()."""
from dataclasses import replace
from functools import wraps


def with_swim_status(decode):
    @wraps(decode)
    def wrapped(data, sequence):
        lines = data.splitlines(keepends=True)
        status = [line for line in lines if line.startswith(b'SW\t')]
        if not status:
            return decode(data, sequence)
        if len(status) != 1 or status[0].rstrip(b'\r\n') not in (b'SW\t0', b'SW\t1'):
            from wotlkbuddy.live.codec import TelemetryError
            raise TelemetryError('Invalid swimming observation')
        core = b''.join(line for line in lines if not line.startswith(b'SW\t'))
        return replace(decode(core, sequence), swimming=status[0].strip() == b'SW\t1')
    return wrapped
