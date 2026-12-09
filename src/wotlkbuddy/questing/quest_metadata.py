"""Optional server-exported quest eligibility metadata; no quest-ID rules."""
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
import csv

# WotLK DBC numeric race/class IDs, not character-specific policy.
RACES=dict(zip(('Human','Orc','Dwarf','NightElf','Undead','Tauren','Gnome',
                'Troll','BloodElf','Draenei'),(1,2,3,4,5,6,7,8,10,11)))
CLASSES=dict(zip(('Warrior','Paladin','Hunter','Rogue','Priest','DeathKnight',
                  'Shaman','Mage','Warlock','Druid'),(1,2,3,4,5,6,7,8,9,11)))


def character_tokens(state):
    resources=getattr(state,'resources',None)
    race=getattr(resources,'race_token','')
    cls=getattr(resources,'class_token','')
    def normalized(token,choices):
        key=token.replace(' ','').replace('_','').casefold()
        return next((name for name in choices if name.casefold()==key),'')
    return ('Undead' if race.casefold()=='scourge' else normalized(race,RACES),
            normalized(cls,CLASSES))


def condition_identity(state):
    """Race and class for profile conditions, from live telemetry.

    Live telemetry always carries both. Synthetic states without them keep the
    historical Undead Mage values so offline fixtures behave as before.
    """
    race,cls=character_tokens(state)
    return race or 'Undead', cls or 'Mage'


@dataclass(frozen=True)
class QuestMetadata:
    quest_id: int
    minimum: int
    level: int
    maximum: int
    races: int
    classes: int
    previous: int
    exclusive_group: int
    quest_type: int
    next_quest: int = 0

    def character_eligible(self,state,*,recommended_level=True):
        level=state.player.level
        race,_cls=character_tokens(state)
        def mask_allows(mask,token,ids):
            return not mask or (token in ids and bool(mask & (1<<(ids[token]-1))))
        # The live realm enforces MinLevel/MaxLevel/QuestLevel/AllowableRaces
        # and nothing else: its quest_template has no class column, and class
        # quests here are separate quest IDs already gated by profile <If>
        # conditions.  A static class mask can therefore only produce false
        # negatives against this realm, so it is deliberately not applied.
        return (self.quest_type!=1 and level>=self.minimum
                and (not self.maximum or level<=self.maximum)
                and (not recommended_level or self.level<=0 or self.level<=level)
                and mask_allows(self.races,race,RACES))

class QuestCatalog(dict):
    """Index reverse NextQuestID links and exclusive groups once per snapshot."""
    def __init__(self,rows,*,authoritative=False):
        super().__init__(rows)
        self.authoritative=authoritative
        self.previous_links={}
        self.groups={}
        for qid,rule in self.items():
            if rule.next_quest:
                self.previous_links.setdefault(rule.next_quest,set()).add(qid)
            if rule.exclusive_group:
                self.groups.setdefault(rule.exclusive_group,set()).add(qid)

    def eligible(self,rule,state,active,done):
        """Remote discovery retains its recommended-level preference."""
        return self.discovery_eligible(rule,state,active,done,recommended_level=True)

    def discovery_eligible(self,rule,state,active,done,*,recommended_level=False):
        if rule is None:
            return True
        if not rule.character_eligible(state,recommended_level=recommended_level):
            return False
        if not self.authoritative:
            return True
        # Only local realm exports authorize additional discovery filters.
        # Missing completion history is unknown, not a permanent blacklist.
        _,cls=character_tokens(state)
        if rule.classes and cls in CLASSES and not rule.classes & (1<<(CLASSES[cls]-1)):
            return False
        return not active_predecessor_pending(rule,active,done)

    def predecessor_ready(self,p,active,done):
        if p<0:
            # Negative requirements depend on live quest status. Leave the
            # more complex grouped case to the server.
            return -p in active
        if p not in done:
            return False
        prior=self.get(p)
        if prior and prior.exclusive_group<0:
            return self.groups.get(prior.exclusive_group,set()) <= done
        return True


def nearby_offer_eligible(rule, state, *, metadata=None, active=(), done=()):
    """Defer confirmed active prerequisites only for authoritative local data."""
    if isinstance(metadata,QuestCatalog):
        return metadata.discovery_eligible(rule,state,active,done)
    return rule is None or rule.character_eligible(state,recommended_level=False)


def active_predecessor_pending(rule, active, done):
    """An upstream chain hint may defer work, never permanently blacklist it."""
    return bool(rule and rule.previous > 0 and rule.previous in active
                and rule.previous not in done)


def quest_eligible(metadata,rule,state,active,done):
    catalog=metadata if isinstance(metadata,QuestCatalog) else QuestCatalog(metadata)
    return catalog.eligible(rule,state,active,done)


def read_quest_metadata(path):
    """Strict TSV reader: malformed local data cannot silently alter eligibility."""
    rows={}
    with Path(path).open(encoding='utf-8-sig',newline='') as stream:
        for line,row in enumerate(csv.reader(stream,delimiter='\t'),1):
            if not row:
                continue
            try:
                data=QuestMetadata(*map(int,row))
            except (TypeError,ValueError) as exc:
                raise ValueError(f'Invalid quest metadata at line {line}') from exc
            if (data.quest_id<=0 or data.quest_id in rows or
                    not 0<=data.minimum<=255 or not -1<=data.level<=255 or
                    not 0<=data.maximum<=255 or data.races<0 or data.classes<0 or
                    data.quest_type not in (0,1,2) or data.next_quest<0):
                raise ValueError(f'Invalid or duplicate quest metadata at line {line}')
            rows[data.quest_id]=data
    if not rows:
        raise ValueError('Quest metadata export is empty')
    return QuestCatalog(rows,authoritative=Path(path).name=='QuestMetadata.local.tsv')


@lru_cache(maxsize=4)
def cached_metadata(path,mtime_ns,size):
    return read_quest_metadata(path)


def load_metadata(path):
    stat=path.stat()
    return cached_metadata(path.resolve(),stat.st_mtime_ns,stat.st_size)


def metadata_for(db):
    path=getattr(db,'path',None)
    if not isinstance(path,(str,Path)):
        return {}
    base=Path(path)
    xml=base.with_name('QuestCatalog.realm.xml')
    if xml.is_file():
        from wotlkbuddy.questing.realm_quest_catalog import load_realm_catalog
        return load_realm_catalog(xml)
    for name in ('QuestMetadata.local.tsv','QuestMetadata.tsv'):
        candidate=base.with_name(name)
        if candidate.is_file():
            return load_metadata(candidate)
    return load_metadata(Path(__file__).with_name('QuestMetadata.upstream.tsv'))


def catalog_giver_matches(metadata,step):
    """For a realm XML, the giver must exist in the authoritative relation index."""
    match=getattr(metadata,'giver_matches',None)
    kind='gameobject' if getattr(step,'giver_type','npc')=='object' else 'creature'
    return not callable(match) or match(step.quest_id,kind,step.entry)
