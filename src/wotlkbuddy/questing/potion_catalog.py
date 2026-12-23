"""Read-only realm potion vendor catalog. Prices are hints, never purchase authority."""
from dataclasses import dataclass
import csv
from pathlib import Path

HEALTH_RANKS=(118,858,929,1710,3928,13446,22829,33447)
MANA_RANKS=(2455,3385,3827,6149,13443,13444,22832,33448)
POTION_IDS=frozenset(HEALTH_RANKS+MANA_RANKS)


@dataclass(frozen=True)
class PotionVendor:
    entry: int
    name: str
    item: int
    required_level: int
    price: int
    stock: int
    faction: int = 0        # realm faction template; 0 when the export has none


def catalog_path(db):
    path=getattr(db,'path',None)
    return Path(path).parent/'PotionVendors.local.tsv' if path else Path(__file__).resolve().parents[3]/'datadb/PotionVendors.local.tsv'


def load_catalog(path):
    """Explicit local TSV; absence disables procurement, not gameplay."""
    path=Path(path)
    if not path.is_file():
        return ()
    if path.stat().st_size>8*1024*1024:
        raise ValueError('Potion vendor catalog exceeds bounded size')
    rows={}
    with path.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream,delimiter='\t')
        if set(reader.fieldnames or ())-{'faction'}!={'entry','name','item','required_level','price','stock'}:
            raise ValueError('Unexpected potion catalog columns')
        for row in reader:
            record=PotionVendor(int(row['entry']),row['name'].strip(),int(row['item']),
                                int(row['required_level']),int(row['price']),int(row['stock']),
                                int(row.get('faction') or 0))
            if (record.entry<=0 or not record.name or record.item not in POTION_IDS
                    or not 0<=record.required_level<=80 or record.price<=0 or record.stock<0):
                raise ValueError('Invalid potion vendor row')
            key=record.entry,record.item
            if key in rows and rows[key]!=record:
                raise ValueError('Conflicting potion vendor rows')
            rows[key]=record
    return tuple(sorted(rows.values(),key=lambda r:(r.entry,r.item)))


# Height a vendor may sit from us and still count as reachable. Capital
# interiors and town terraces differ by tens of yards -- the Undercity floor is
# ~83 yards below the surrounding Silverpine surface -- and the default ±12
# yard band of ``CreatureSpawnDatabase.nearby`` is a density filter. Using it
# here means an empty potion reserve finds nobody at all. Walking there is
# still proved by navigation, which declines the visit when no route exists.
VENDOR_HEIGHT_TOLERANCE = 150.


def local_suppliers(rows,db,*,map_id,origin,level,wanted,radius=120):
    """Associate actual spawns with known suppliers, not guessed NPC IDs."""
    if not 1<=radius<=1800:
        raise ValueError('Invalid local potion vendor radius')
    eligible={}
    for row in rows:
        if row.item in wanted and row.required_level<=level:
            eligible.setdefault(row.entry,[]).append(row)
    result=[]
    for spawn in db.nearby(map_id,origin,radius=radius,z_band=VENDOR_HEIGHT_TOLERANCE):
        offers=eligible.get(spawn.entry,())
        if offers and spawn.position.distance_to(origin)<=radius:
            names={r.name for r in offers}
            if len(names)==1:
                result.append((spawn,next(iter(names)),tuple(offers)))
    return tuple(sorted(result,key=lambda v:(origin.distance_to(v[0].position),v[0].entry)))
