"""Optional atomic inventory/merchant observation for standard potions."""
from dataclasses import dataclass,replace
from functools import wraps

HEALTH_RANKS=(118,858,929,1710,3928,13446,22829,33447)
MANA_RANKS=(2455,3385,3827,6149,13443,13444,22832,33448)
MANA_GEMS=(5514,5513,8007,8008,22044,33312)     # conjured; combat/mage_extras.py
# Stat scrolls ride along in the same bag observation (questing/scrolls.py).
STAT_SCROLLS=frozenset((954,955,1180,1181,1477,1478,1711,1712,2289,2290,3012,3013,
    4419,4421,4422,4424,4425,4426,10305,10306,10307,10308,10309,10310,
    27498,27499,27500,27501,27502,27503,33457,33458,33459,33460,33461,33462,
    37091,37092,37093,37094,37097,37098,43463,43464,43465,43466,43467,43468))
IDS=frozenset(HEALTH_RANKS+MANA_RANKS+MANA_GEMS)|STAT_SCROLLS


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
            raise ValueError(f'Invalid potion observation: {parts[0]!r}, header seen={header is not None}, fields={len(parts)}, flag={parts[-1][:24]!r}')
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


def report_invalid_potions(reason, sample):
    from wotlkbuddy.live.console_log import log_console
    # repr escapes control characters; keep diagnostic output bounded.
    log_console('Warning: potion telemetry rejected; potion use and procurement disabled for this frame: '
                +repr(reason[:180])+'; sample='+repr(sample)[:320])


def with_potion_status(decode):
    warned=False
    @wraps(decode)
    def wrapped(data,sequence):
        nonlocal warned
        prefixes=(b'PH\t',b'PB\t',b'PV\t')
        lines=data.splitlines(keepends=True)
        rows=[line for line in lines if line.startswith(prefixes)]
        if not rows:
            return decode(data,sequence)
        try:
            observation=parse_potion_rows([row.decode('utf-8').rstrip('\r\n') for row in rows])
        except (ValueError,UnicodeError) as exc:
            # This optional extension is atomic. Never trust its partial rows
            # or fall back to a legacy slot after a malformed modern block.
            if not warned:
                report_invalid_potions(str(exc), tuple(rows[:3]))
                warned=True
            observation=PotionObservation(False,False,False,(),())
        core=b''.join(line for line in lines if not line.startswith(prefixes))
        return replace(decode(core,sequence),potion_inventory=observation)
    return wrapped
