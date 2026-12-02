"""Read-only taxi frame observations. UI indices are never persistent node IDs."""
from dataclasses import dataclass,replace
from functools import wraps


@dataclass(frozen=True)
class TaxiRow:
    index: int
    kind: str
    cost: int
    name: str


@dataclass(frozen=True)
class TaxiObservation:
    riding: bool
    visible: bool
    rows: tuple

    @property
    def complete(self):
        return self.visible and bool(self.rows) and sum(r.kind=='CURRENT' for r in self.rows)==1


def parse_taxi_rows(lines):
    header=None
    rows=[]
    for line in lines:
        fields=line.split('\t')
        if fields[0]=='TX':
            if header is not None or len(fields)!=4 or any(v not in ('0','1') for v in fields[1:3]):
                raise ValueError('Invalid taxi header')
            header=(fields[1]=='1',fields[2]=='1',int(fields[3]))
            if not 0<=header[2]<=256 or (not header[1] and header[2]):
                raise ValueError('Invalid taxi row count')
        elif fields[0]=='TN':
            if header is None or len(fields)!=5:
                raise ValueError('Taxi row without header')
            index,kind,cost,name=int(fields[1]),fields[2],int(fields[3]),fields[4]
            if (index!=len(rows)+1 or kind not in ('CURRENT','REACHABLE','NONE','DISTANT')
                    or not name or len(name)>100 or
                    (kind=='REACHABLE' and not 0<=cost<2**31) or
                    (kind!='REACHABLE' and cost!=-1)):
                raise ValueError('Invalid taxi node')
            rows.append(TaxiRow(index,kind,cost,name))
    if header is None:
        return None
    if len(rows)!=header[2]:
        raise ValueError('Incomplete taxi observation')
    return TaxiObservation(header[0],header[1],tuple(rows))


def with_taxi_telemetry(decode):
    """Validate optional rows atomically without expanding the legacy decoder."""
    @wraps(decode)
    def wrapped(data,sequence):
        lines=data.splitlines(keepends=True)
        taxi=[line for line in lines if line.startswith((b'TX\t',b'TN\t'))]
        if not taxi:
            return decode(data,sequence)
        try:
            observation=parse_taxi_rows([line.decode('utf-8').rstrip('\r\n') for line in taxi])
        except (ValueError,UnicodeError) as exc:
            from wotlkbuddy.live.codec import TelemetryError
            raise TelemetryError(str(exc)) from exc
        core=b''.join(line for line in lines if not line.startswith((b'TX\t',b'TN\t')))
        return replace(decode(core,sequence),taxi=observation)
    return wrapped
