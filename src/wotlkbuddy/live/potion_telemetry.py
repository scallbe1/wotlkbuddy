"""Optional atomic inventory/merchant observation for standard potions."""
from dataclasses import dataclass,replace
from functools import wraps

HEALTH_RANKS=(118,858,929,1710,3928,13446,22829,33447)
MANA_RANKS=(2455,3385,3827,6149,13443,13444,22832,33448)
IDS=frozenset(HEALTH_RANKS+MANA_RANKS)


@dataclass(frozen=True)
class PotionStack:
    bag: int
    slot: int
    item: int
    quantity: int
    level: int
    ready: bool


@dataclass(frozen=True)
class PotionOffer:
    index: int
    item: int
    price: int
    stock: int
    level: int
    usable: bool


@dataclass(frozen=True)
class PotionObservation:
    bag_complete: bool
    shop_complete: bool
    uses_mana: bool
    stacks: tuple
    offers: tuple


def parse_potion_rows(rows):
    header=None
    stacks={}
    offers={}
    for row in rows:
        parts=row.split('\t')
        if parts[0]=='PH':
            if header is not None or len(parts)!=5 or any(v not in ('0','1') for v in parts[1:4]):
                raise ValueError('Invalid potion header')
            header=tuple(map(int,parts[1:]))
        elif header is None or len(parts)!=7 or parts[-1] not in ('0','1'):
            raise ValueError('Invalid potion observation')
        elif parts[0]=='PB':
            bag,slot,item,qty,level,ready=map(int,parts[1:])
            if (not 0<=bag<=4 or not 1<=slot<=36 or item not in IDS or not 1<=qty<=200
                    or not 0<=level<=80 or (bag,slot) in stacks):
                raise ValueError('Invalid potion bag row')
            stacks[bag,slot]=PotionStack(bag,slot,item,qty,level,bool(ready))
        elif parts[0]=='PV':
            index,item,price,stock,level,usable=map(int,parts[1:])
            if (not 1<=index<=120 or item not in IDS or not 0<price<2**31
                    or not -1<=stock<2**31 or not 0<=level<=80 or index in offers):
                raise ValueError('Invalid potion merchant row')
            offers[index]=PotionOffer(index,item,price,stock,level,bool(usable))
    if header is None or not 0<=header[3]<=100 or header[3]!=len(stacks)+len(offers):
        raise ValueError('Incomplete potion observations')
    return PotionObservation(*(bool(v) for v in header[:3]),tuple(stacks.values()),tuple(offers.values()))


def with_potion_status(decode):
    @wraps(decode)
    def wrapped(data,sequence):
        prefixes=(b'PH\t',b'PB\t',b'PV\t')
        lines=data.splitlines(keepends=True)
        rows=[line for line in lines if line.startswith(prefixes)]
        if not rows:
            return decode(data,sequence)
        try:
            observation=parse_potion_rows([row.decode('utf-8').rstrip('\r\n') for row in rows])
        except (ValueError,UnicodeError) as exc:
            from wotlkbuddy.live.codec import TelemetryError
            raise TelemetryError(str(exc)) from exc
        core=b''.join(line for line in lines if not line.startswith(prefixes))
        return replace(decode(core,sequence),potion_inventory=observation)
    return wrapped
