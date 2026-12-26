"""Read-only subset importer for Likon69/Questing-profiles questing XML (Horde and Alliance).

All coordinates stay in WORLD X/Y/Z. Conditions and custom behaviors are
reported rather than executed when we cannot prove their semantics. No C#,
Lua, or arbitrary profile code is evaluated here.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.faction_catalog import faction_of


class ProfileError(ValueError):
    """Profile is malformed, out of scope, or unsupported."""


FACTION_DIRECTORIES = {'horde': 'Horde', 'alliance': 'Alliance'}
MAGE_RACES = ('Undead', 'Orc', 'Troll', 'BloodElf', 'Human', 'Gnome', 'Draenei')


def faction_directory(race: str) -> str:
    """Profile tree name ('Horde' or 'Alliance') for the character's race."""
    faction = faction_of(race)
    if faction is None:
        raise ProfileError(f'Unknown race {race!r}: cannot choose a faction profile')
    return FACTION_DIRECTORIES[faction]


def _faction_directory_of(path: Path, root: Path) -> str | None:
    """Closest Horde/Alliance ancestor of ``path`` below ``root``, if any."""
    for ancestor in path.parents:
        if not ancestor.is_relative_to(root):
            return None
        for name in FACTION_DIRECTORIES.values():
            if ancestor.name.casefold() == name.casefold():
                return name
    return None


def faction_tree_of(path: str | Path) -> str | None:
    """'Horde' or 'Alliance' when ``path`` lies in such a profile tree."""
    resolved = Path(path).resolve()
    return _faction_directory_of(resolved, Path(resolved.anchor))


def faction_profiles(faction: str, profiles_root: str | Path) -> list[Path]:
    """Bundled, then external, profile files in one faction's tree."""
    paths = sorted((native_profiles_root() / faction).glob('**/*.xml'))
    root = Path(profiles_root).expanduser().resolve()
    if root.is_dir():
        paths += sorted(root.glob(f'**/{faction}/**/*.xml'))
    return paths


@dataclass(frozen=True)
class Source:
    kind: str
    entry: int
    name: str = ''


@dataclass(frozen=True)
class ObjectiveSpec:
    kind: str
    entry: int
    count: int
    sources: tuple[Source, ...]
    hotspots: tuple[Vec3, ...]
    realm_journal_name: str = ''  # exact evidence required for catalog-derived objectives


@dataclass(frozen=True)
class QuestSpec:
    quest_id: int
    name: str
    objectives: tuple[ObjectiveSpec, ...]


@dataclass(frozen=True)
class VendorSpec:
    name: str
    entry: int
    kind: str
    world_position: Vec3
    train_class: str = ''


@dataclass(frozen=True)
class OrderStep:
    kind: str
    quest_id: int = 0
    name: str = ''
    entry: int = 0
    objective_type: str = ''
    count: int = 0
    world_position: Vec3 | None = None
    conditions: tuple[str, ...] = ()
    supported: bool = True
    detail: str = ''
    npc_name: str = ''  # source GiverName/TurnInName; never infer from NPC ID
    giver_type: str = 'npc'  # 'object' when GiverType="Object" (poster/keg givers)


@dataclass(frozen=True)
class QuestingProfile:
    name: str
    source_path: str
    quests: tuple[QuestSpec, ...]
    vendors: tuple[VendorSpec, ...]
    steps: tuple[OrderStep, ...]
    min_durability: float
    min_free_bag_slots: int
    unsupported_tags: tuple[str, ...]
    zone_anchor_hint: tuple[float, float] | None = None


def _tag(element: ET.Element) -> str:
    return str(element.tag).split('}')[-1].lower()


def _attrs(element: ET.Element) -> dict[str, str]:
    return {k.lower(): v for k, v in element.attrib.items()}


def _positive(attrs: dict[str, str], *keys: str, default: int | None = None) -> int:
    raw = next((attrs[k.lower()] for k in keys if k.lower() in attrs), None)
    if raw is None:
        if default is None:
            raise ProfileError('Missing positive ID: ' + '/'.join(keys))
        return default
    try:
        number = int(raw)
    except ValueError as exc:
        raise ProfileError('Invalid ID/count: ' + str(raw)) from exc
    if number <= 0:
        raise ProfileError('ID/count must be positive')
    return number


def _xyz(attrs: dict[str, str]) -> Vec3 | None:
    present = [k in attrs for k in ('x', 'y', 'z')]
    if not any(present):
        return None
    if not all(present):
        raise ProfileError('World location requires X, Y and Z')
    try:
        import math
        values = [float(attrs[k]) for k in ('x', 'y', 'z')]
        if not all(math.isfinite(v) for v in values):
            raise ValueError('non-finite position')
        return Vec3(*values)
    except ValueError as exc:
        raise ProfileError('Invalid world X/Y/Z') from exc


def _objective(element: ET.Element) -> ObjectiveSpec:
    a = _attrs(element)
    kind = a.get('type', '')
    fields = {
        'KillMob': ('mobid', 'killcount'),
        'CollectItem': ('itemid', 'collectcount'),
        'UseObject': ('objectid', 'usecount'),
    }
    if kind not in fields:
        raise ProfileError('Unsupported objective type: ' + kind)
    field, counter = fields[kind]
    sources = []
    hotspots = []
    for child in element.iter():
        tag, ca = _tag(child), _attrs(child)
        if tag in ('mob', 'gameobject', 'vendor') and 'id' in ca:
            sources.append(Source(tag, _positive(ca, 'id'), ca.get('name', '')))
        if tag == 'hotspot':
            point = _xyz(ca)
            if point is not None:
                hotspots.append(point)
    return ObjectiveSpec(kind, _positive(a, field), _positive(a, counter, 'count', default=1),
                         tuple(sources), tuple(hotspots))


def load_questing_profile(path: str | Path) -> QuestingProfile:
    path = Path(path)
    if path.stat().st_size > 3_000_000:
        raise ProfileError('Profile exceeds 3 MB size limit')
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise ProfileError(f'Invalid XML: {exc}') from exc
    if _tag(root) not in ('hbprofile', 'profile'):
        raise ProfileError('Expected Honorbuddy HBProfile root')
    name = root.findtext('Name') or path.stem
    quests: list[QuestSpec] = []
    for quest in root.findall('Quest'):
        qa = _attrs(quest)
        objectives = tuple(_objective(o) for o in quest if _tag(o) == 'objective')
        quests.append(QuestSpec(_positive(qa, 'id', 'questid'), qa.get('name', ''), objectives))
    vendors: list[VendorSpec] = []
    for v in root.findall('./Vendors/Vendor'):
        va = _attrs(v)
        position = _xyz(va)
        if position is not None:
            vendors.append(VendorSpec(va.get('name', ''), _positive(va, 'entry', 'id'),
                                      va.get('type', ''), position,
                                      va.get('trainclass', '')))
    order = root.find('QuestOrder')
    if order is None:
        raise ProfileError('No QuestOrder in source XML')
    steps: list[OrderStep] = []
    unsupported: set[str] = set()

    def walk(element: ET.Element, conditions: tuple[str, ...] = ()) -> None:
        if len(steps) >= 5000:
            raise ProfileError('Quest order exceeds 5000 actions')
        tag, a = _tag(element), _attrs(element)
        if tag == 'if':
            condition = a.get('condition', '').strip()
            if not condition:
                raise ProfileError('If has no Condition')
            for child in element:
                walk(child, conditions + (condition,))
            return
        if tag in ('pickup', 'turnin', 'objective', 'runto', 'moveto'):
            qid = _positive(a, 'questid', default=0) if 'questid' in a else 0
            if tag in ('pickup', 'turnin', 'objective') and qid == 0:
                raise ProfileError(tag + ' missing QuestId')
            if tag == 'pickup':
                entry = _positive(a, 'giverid')
            elif tag == 'turnin':
                entry = _positive(a, 'turninid')
            elif tag == 'objective':
                kind = a.get('type', '')
                key = {'KillMob': 'mobid', 'CollectItem': 'itemid',
                       'UseObject': 'objectid'}.get(kind)
                if key is None:
                    unsupported.add('Objective:' + kind)
                    steps.append(OrderStep('Objective', qid, a.get('questname', ''),
                                           conditions=conditions, supported=False,
                                           detail='Unsupported objective type: ' + kind))
                    return
                entry = _positive(a, key)
            else:
                entry = 0
            count = (_positive(a, 'killcount', 'collectcount', 'usecount', 'count', default=1)
                     if tag == 'objective' else 0)
            steps.append(OrderStep(tag, qid, a.get('questname', a.get('name', '')),
                                   entry, a.get('type', ''), count,
                                   _xyz(a), conditions, True,
                                   npc_name=a.get('givername' if tag == 'pickup'
                                                  else 'turninname', ''),
                                   giver_type=('object' if tag in ('pickup','turnin')
                                               and a.get('givertype' if tag=='pickup' else 'turnintype', '').strip().lower()
                                               == 'object' else 'npc')))
            return
        # UserSettings and Message are passive metadata / display hints. No
        # side effects are applied merely by loading the profile.
        if tag == 'custombehavior' and a.get('file', '').lower() in ('usersettings', 'message'):
            return
        # Nested loops / scripted conditions / transport / vending commands
        # cannot be interpreted safely yet. Mark a blocking action instead
        # of silently skipping it, because quest order must be respected.
        detail = a.get('file', '') if tag == 'custombehavior' else ''
        unsupported.add(tag + ((':' + detail) if detail else ''))
        steps.append(OrderStep(tag, conditions=conditions, supported=False, detail=detail))

    for step in order:
        walk(step)
    def read_float(tag: str, default: float) -> float:
        raw = root.findtext(tag)
        if raw is None:
            return default
        try:
            value = float(raw)
            if not (0 <= value <= 1):
                raise ValueError()
            return value
        except ValueError as exc:
            raise ProfileError(f'Invalid {tag}') from exc

    def read_int(tag: str, default: int) -> int:
        raw = root.findtext(tag)
        try:
            value = int(raw) if raw is not None else default
            if not (0 <= value <= 200):
                raise ValueError()
            return value
        except ValueError as exc:
            raise ProfileError(f'Invalid {tag}') from exc

    return QuestingProfile(name, str(path), tuple(quests), tuple(vendors), tuple(steps),
                        read_float('MinDurability', 0.2), read_int('MinFreeBagSlots', 2),
                        tuple(sorted(unsupported)))


def load_vendor_catalog(profiles_root: str | Path, *,
                              selected_profile_path: str | Path | None = None,
                              max_files: int = 3000) -> tuple[VendorSpec, ...]:
    """Index local Vendor entries from the selected profile's faction tree.

    The Auto-Loader may select a nested path such as
    <profiles_root>/Profile v3/Horde/Starter Guides/...; it does not require
    a top-level <profiles_root>/Horde. Resolve the closest Horde or Alliance
    directory from the selected profile that already passed Auto-Loader
    containment checks. Without a selected profile, use the single faction
    tree directly under the root. Never walk the other faction's directory or
    arbitrary directories just to discover vendors.
    """
    root = Path(profiles_root).expanduser().resolve()
    faction_root = None
    if selected_profile_path is not None:
        selected = Path(selected_profile_path).expanduser().resolve()
        # Synthetic callers may not have a materialized profile path; retain
        # the single-faction-tree fallback below in that case. Real selected profiles
        # have already been loaded from disk and are strictly contained.
        if selected.is_file():
            native = native_profiles_root().resolve()
            if selected.is_relative_to(native) and not selected.is_relative_to(root):
                # Native selection must not break the existing merchant catalog.
                # Scan the trusted packaged tree plus the known import tree if present.
                native_vendors = load_vendor_catalog(
                    native, selected_profile_path=selected, max_files=max_files)
                faction = _faction_directory_of(selected, native)
                for imported in (root, root / 'Profile v3'):
                    if faction is not None and (imported / faction).is_dir():
                        return native_vendors + _scan_vendor_tree(
                            (imported / faction).resolve(), max_files)
                return native_vendors
            if not selected.is_relative_to(root):
                raise ProfileError(
                    'Selected profile must remain under the profiles root')
            faction = _faction_directory_of(selected, root)
            if faction is None:
                raise ProfileError(
                    'Selected profile is not in a Horde or Alliance directory')
            faction_root = next(a for a in selected.parents
                                if a.name.casefold() == faction.casefold())
    if faction_root is None:
        trees = [(root / name).resolve() for name in FACTION_DIRECTORIES.values()]
        trees = [t for t in trees if t.is_dir() and t.is_relative_to(root)]
        if len(trees) > 1:
            raise ProfileError('Both Horde and Alliance profile trees exist; '
                               'pass the selected profile to choose one')
        faction_root = trees[0] if trees else None
    if (faction_root is None or not faction_root.is_dir()
            or not faction_root.is_relative_to(root)):
        raise ProfileError(
            'Vendor catalog directory not available for selected profile tree')
    return _scan_vendor_tree(faction_root, max_files)


def _scan_vendor_tree(faction_root: Path, max_files: int) -> tuple[VendorSpec, ...]:
    results: dict[tuple[int, str, str, float, float, float, str], VendorSpec] = {}
    scanned = 0
    for path in sorted(faction_root.rglob('*.xml')):
        resolved = path.resolve()
        if not resolved.is_relative_to(faction_root) or not resolved.is_file():
            continue
        scanned += 1
        if scanned > max_files:
            raise ProfileError('Vendor catalog exceeds bounded XML file count')
        if resolved.stat().st_size > 3_000_000:
            continue
        try:
            tree = ET.parse(resolved)
        except ET.ParseError:
            continue  # Some unrelated profile XMLs may be malformed.
        for vendor in tree.findall('./Vendors/Vendor'):
            attrs = _attrs(vendor)
            xyz = _xyz(attrs)
            if xyz is None:
                continue
            try:
                entry = _positive(attrs, 'entry', 'id')
            except ProfileError:
                continue
            name = attrs.get('name', '').strip()
            kind = attrs.get('type', '').strip()
            if not name or not kind:
                continue
            spec = VendorSpec(name, entry, kind, xyz,
                              attrs.get('trainclass', '').strip())
            key = (spec.entry, spec.name, spec.kind,
                   xyz.x, xyz.y, xyz.z, spec.train_class)
            results[key] = spec
    return tuple(results.values())


# Never evaluate arbitrary strings from upstream profiles as Python or C#.
_TOKEN = re.compile(r'\s*(\&\&|\|\||==|!=|<=|>=|[()!<>]|[A-Za-z_][\w.]*|\d+)')
_UNKNOWN = object()


def condition_value(expression: str, *, level: int, race: str,
                    class_name: str = 'Mage', map_id: int | None = None,
                    active_quests: set[int] | None = None,
                    completed_quests: set[int] | None = None) -> bool | None:
    """Evaluate only a small, explicitly understood HB boolean grammar.

    None means *unknown*, not false. All unsupported expressions fail closed.
    """
    faction = faction_of(race)
    tokens: list[str] = []
    position = 0
    while position < len(expression):
        m = _TOKEN.match(expression, position)
        if not m:
            return None
        tokens.append(m.group(1))
        position = m.end()
    i = 0
    def pop(token: str | None = None) -> str:
        nonlocal i
        if i >= len(tokens) or (token is not None and tokens[i] != token):
            raise ValueError('Unexpected condition token')
        result = tokens[i]
        i += 1
        return result
    def peek() -> str | None:
        return tokens[i] if i < len(tokens) else None
    def atom():
        if peek() == '(':
            pop('(')
            result = logical_or()
            pop(')')
            return result
        word = pop()
        if word.isdigit():
            return int(word)
        values = {'Me.Level': level, 'Me.Class': class_name or _UNKNOWN,
                  'Me.Race': race or _UNKNOWN,
                  'Me.IsHorde': (_UNKNOWN if faction is None else faction == 'horde'),
                  'Me.IsAlliance': (_UNKNOWN if faction is None else faction == 'alliance'),
                  'Me.MapId': map_id if map_id is not None else _UNKNOWN,
                  'True': True, 'False': False, 'true': True, 'false': False}
        if word.startswith('WoWClass.') or word.startswith('WoWRace.'):
            return word.split('.', 1)[1]
        if word in ('IsQuestCompleted', 'HasQuest') and peek() == '(':
            pop('(')
            qid = pop()
            pop(')')
            if not qid.isdigit():
                return _UNKNOWN
            if word == 'HasQuest':
                return int(qid) in active_quests if active_quests is not None else _UNKNOWN
            if completed_quests is not None:
                return int(qid) in completed_quests
            return _UNKNOWN
        return values.get(word, _UNKNOWN)
    def comparison():
        lhs = atom()
        if peek() in ('==', '!=', '<', '>', '<=', '>='):
            op = pop()
            rhs = atom()
            if lhs is _UNKNOWN or rhs is _UNKNOWN:
                return _UNKNOWN
            if op in ('<', '>', '<=', '>=') and (type(lhs) is not int or type(rhs) is not int):
                return _UNKNOWN
            return {'==': lambda: lhs == rhs, '!=': lambda: lhs != rhs,
                    '<': lambda: lhs < rhs, '>': lambda: lhs > rhs,
                    '<=': lambda: lhs <= rhs, '>=': lambda: lhs >= rhs}[op]()
        return lhs
    def unary():
        if peek() == '!':
            pop('!')
            val = unary()
            return _UNKNOWN if val is _UNKNOWN else not bool(val)
        return comparison()
    def logical_and():
        val = unary()
        while peek() == '&&':
            pop('&&')
            other = unary()
            val = False if val is False or other is False else (
                _UNKNOWN if val is _UNKNOWN or other is _UNKNOWN else bool(val and other))
        return val
    def logical_or():
        val = logical_and()
        while peek() == '||':
            pop('||')
            other = logical_and()
            val = True if val is True or other is True else (
                _UNKNOWN if val is _UNKNOWN or other is _UNKNOWN else bool(val or other))
        return val
    try:
        value = logical_or()
        if i != len(tokens) or value is _UNKNOWN:
            return None
        if isinstance(value, bool):
            return value
        return None
    except (TypeError, ValueError):
        return None


def native_profiles_root() -> Path:
    """Installed, version-controlled profiles shipped with WotLKBuddy."""
    return Path(__file__).resolve().parent.parent / 'profiles'


def bundled_questing_profiles() -> Path:
    """The Likon69/Questing-profiles tree, imported into this repository
    (questing_profiles/README.md): the default --profiles-root."""
    return Path(__file__).resolve().parent.parent / 'questing_profiles'


def select_quest_profile(profiles_root: str | Path, *, level: int,
                         race: str, class_name: str = 'Mage') -> Path:
    """Prefer a bundled profile the native Auto-Loader assigns; else the user's."""
    native = select_profile_from_loader(native_profiles_root(), level=level, race=race,
                                        class_name=class_name, required=False)
    if native is not None:
        return native
    return select_profile_from_loader(profiles_root, level=level, race=race,
                                      class_name=class_name)


def _profile_quest_ids(path: Path) -> frozenset[int]:
    """Every quest the profile handles: defined objectives and its pick-up,
    objective and hand-in steps.

    Delivery quests have no <Quest> definition: live 20261213-212047 the
    Silverpine profile (The Decrepit Ferry, The Hidden Niche, Beren's Peril,
    Journey to Hillsbrad Foothills) counted as one quest, tied with the Mage
    class quests (one), and lost on file-name order; the ferry hand-in 300
    yards away was dropped and Tras set off for Tarren Mill.
    """
    try:
        profile = load_questing_profile(path)
    except Exception:
        return frozenset()
    return frozenset({q.quest_id for q in profile.quests}
                     | {s.quest_id for s in profile.steps if getattr(s, 'quest_id', 0)})


def journal_loyal_profile(chosen: Path, journal_quest_ids,
                          profiles_root: str | Path, map_id: int | None = None) -> Path | None:
    """Return a profile covering journal quests the level-selected one misses.

    Levelling past a band must not orphan active quests: the character at
    level 13 still carrying 'Wanted: Maggot Eye' (398) must finish Tirisfal
    before The Barrens profile goes live (run 20261129-081239: the level-13
    band switch unloaded the only profile that mentioned the journal's sole
    quest, and the bot idled beside a paw that was 48y away).
    With map_id, a profile for the other continent does not count: four quests
    waiting in Hillsbrad are no reason to have no plan in Kalimdor.
    """
    from wotlkbuddy.questing.crossing import profile_map
    journal = frozenset(int(i) for i in journal_quest_ids)
    if not journal or (_profile_quest_ids(chosen) & journal):
        return None
    # Only the chosen profile's own faction tree can hold the character's quests.
    faction = faction_tree_of(chosen)
    if faction is None:
        return None
    candidates = faction_profiles(faction, profiles_root)
    best: Path | None = None
    best_hits = 0
    for path in candidates:
        hits = len(_profile_quest_ids(path) & journal)
        if hits > best_hits and (map_id is None or profile_map(path) in (None, map_id)):
            best, best_hits = path, hits
    return best


def choose_quest_profile(profiles_root: str | Path, *, level: int,
                         race: str, class_name: str = 'Mage',
                         journal_quest_ids=(), map_id=None, log=None) -> Path:
    """Level-band profile, overridden by loyalty to the live journal."""
    chosen = select_quest_profile(profiles_root, level=level, race=race,
                                  class_name=class_name)
    loyal = journal_loyal_profile(chosen, journal_quest_ids, profiles_root, map_id)
    if loyal is not None:
        if log is not None:
            log(f'Journal still holds quests from {loyal.name}; '
                'keeping that profile until the journal clears')
        return loyal
    return chosen


def select_profile_from_loader(profiles_root: str | Path, *, level: int,
                               race: str, class_name: str = 'Mage',
                               required: bool = True) -> Path | None:
    """Follow the *first* LoadProfile match in CopilotBuddy Auto-Loader.

    No profile expression code is run; only our tiny conditions grammar. Never
    resolve a profile outside the supplied root or outside the character's
    own faction directory (Horde or Alliance).
    """
    if not 1 <= level <= 60:
        raise ProfileError('Target level must be 1..60')
    if class_name == 'Mage' and race not in MAGE_RACES:
        raise ProfileError('Unsupported Mage race for WotLK 3.3.5a')
    faction = faction_directory(race)
    root = Path(profiles_root).resolve()
    source = root / 'Auto-Loader.xml'
    if not source.is_file():
        raise ProfileError(f'Missing Auto-Loader.xml under {root}')
    try:
        tree = ET.parse(source).getroot()
    except ET.ParseError as exc:
        raise ProfileError(f'Invalid Auto-Loader: {exc}') from exc
    quest_order = tree.find('QuestOrder')
    if quest_order is None:
        raise ProfileError('Auto-Loader contains no QuestOrder')
    found: Path | None = None
    def walk(node: ET.Element, conditions: tuple[str, ...] = ()) -> None:
        nonlocal found
        if found is not None:
            return
        tag, attrs = _tag(node), _attrs(node)
        if tag == 'if':
            expression = attrs.get('condition', '')
            check = condition_value(expression, level=level, race=race,
                                    class_name=class_name)
            if check is False:
                return
            if check is None:
                # Refuse to silently guess if an unsupported branch could
                # affect the chosen route.
                raise ProfileError('Unresolved Auto-Loader condition: ' + expression)
            for child in node:
                walk(child, conditions + (expression,))
        elif tag == 'custombehavior' and attrs.get('file', '').casefold() == 'loadprofile':
            name = attrs.get('profilename')
            if not name:
                raise ProfileError('LoadProfile missing ProfileName')
            relative = name.replace('\\', '/').lstrip('/') + '.xml'
            resolved = (root / relative).resolve()
            if not resolved.is_relative_to(root) or faction not in resolved.relative_to(root).parts:
                raise ProfileError(f'Profile selection escaped {faction} directory')
            if not resolved.is_file():
                raise ProfileError(f'Loader selected missing profile: {resolved}')
            found = resolved
        elif tag == 'custombehavior' and attrs.get('file', '').casefold() in ('usersettings', 'message'):
            return
        else:
            raise ProfileError('Unsupported Auto-Loader step: ' + tag)
    for node in quest_order:
        if found is None:
            walk(node)
    if found is None and required:
        raise ProfileError(f'No matching {faction} {race} {class_name} profile at level {level}')
    return found
