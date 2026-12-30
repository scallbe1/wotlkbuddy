"""Profile-driven quest-pickup adapter for WoW 3.3.5a with guarded UI identity.

Uses only ordinary Windows keyboard input and the read-only RGB addon. It does
not guess object IDs from names, auto-navigate, or execute arbitrary XML/Lua.
A uniquely verified available-quest menu selection can establish the identity of
an untagged QuestFrame detail panel on the same invocation. The panel alone
never proves identity. All pickups require journal confirmation.
"""
from __future__ import annotations

import re
from time import monotonic, sleep as real_sleep
from typing import Callable, Protocol

from wotlkbuddy.questing.instant_quests import COMPLETE_IF_READY
from wotlkbuddy.live.codec import ClientTelemetry
from wotlkbuddy.live.control import LiveControlError, WindowsKeyboard

# '!' is legal because game-object quest givers are named things like
# "Wanted!"; it has no special meaning inside a slash command argument.
_NPC_NAME = re.compile(r"[A-Za-z][A-Za-z '\-!]{0,79}\Z")
# Every HUD priority kind the bot can report, generated from the one table so
# a new activity can never be rejected by the chat allowlist.
from wotlkbuddy.questing.activity_priority_hud import ACTIVITIES as _PRIORITY_KINDS
_PRIORITY_COMMAND = re.compile(
    r'/wbtpriority (?:' + '|'.join(sorted(map(re.escape, (*_PRIORITY_KINDS, 'clear'))))
    + r') (?:unknown|[0-9]{1,6})')

# Set-1 keyboard scan codes (US QWERTY). Commands are ASCII and fixed/validated.
_LETTERS = dict(zip('qwertyuiopasdfghjklzxcvbnm',
                    [0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19,
                     0x1e, 0x1f, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26,
                     0x2c, 0x2d, 0x2e, 0x2f, 0x30, 0x31, 0x32]))
_DIGITS = dict(zip('1234567890', [0x02, 0x03, 0x04, 0x05, 0x06,
                                   0x07, 0x08, 0x09, 0x0a, 0x0b]))
_AUX_KEYS = {11: 0x0c, 12: 0x0d}    # '-' and '=', the operator's bindings (20261223)
_SPECIAL = {' ': (0x39, False), '/': (0x35, False), ',': (0x33, False),
            '(': (0x0a, True), ')': (0x0b, True),
            "'": (0x28, False), '"': (0x28, True), ';': (0x27, False),
            ':': (0x27, True), '_': (0x0c, True),
            '-': (0x0c, False), '[': (0x1a, False),
            ']': (0x1b, False), '=': (0x0d, False),
            # Giver names carry punctuation: "Wanted!" posters are accepted
            # by /targetexact, and '.'/'?' appear in quest-style punctuation.
            '!': (0x02, True), '?': (0x35, True), '.': (0x34, False)}
_INTERACT_KEYS = {'f': 0x21, 'g': 0x22}
_TURN_RIGHT = 0x20  # 'd' (turn right), Set-1
# Game-object interact aims at a facing cone (~±30 degrees). Observed
# calibrated turn rates on this client run 3.04-3.26 rad/s, so one sweep
# of 2.6s with 9 taps spaces taps <=54 degrees apart: every direction is
# aimed at the object at least once at any turn rate in that band.
_OBJECT_SWEEP_SECONDS = 2.6
_OBJECT_SWEEP_TAPS = 9
_ENTER = 0x1c
_TAB = 0x0f  # WoW default: target nearest enemy (binding must remain Tab)
_SHIFT = 0x2a


class QuestInput(Protocol):
    def wow_is_foreground(self) -> bool: ...
    def emergency_stop_requested(self) -> bool: ...
    def chat(self, command: str) -> None: ...
    def interact(self) -> None: ...
    def sweep_turn_and_interact(self) -> None: ...


def navigate_with_status(
    driver: QuestInput, kind: str, travel: Callable[[], object],
    *, target: str | None = None,
) -> object:
    """Display a sourced destination for the exact span of Detour movement.

    Simulated/test drivers without a native HUD method are unaffected.
    This display update cannot alter a verified path or permit new inputs.
    Always clear on arrival/failure while input focus remains available.
    """
    update = getattr(driver, 'set_navigation_status', None)
    if kind=='enemies':
        tactical_kind=getattr(driver,'hunt_travel_kind',None)
        if tactical_kind in ('detour','retreat'):
            kind=tactical_kind
    if callable(update):
        update(kind, target)
    try:
        return travel()
    finally:
        if (callable(update) and driver.wow_is_foreground() and
                not driver.emergency_stop_requested()):
            activity=getattr(driver,'set_activity_status',None)
            if callable(activity):
                activity('clear')
            update('clear')


def verified_potion_command(command):
    """Only the addon's fixed one-unit potion purchase protocol."""
    match = re.fullmatch(
        r'/wbtbuypotion ([1-9][0-9]{0,2}) ([1-9][0-9]{0,7}) ([1-9][0-9]{0,7}) (0x[Ff]130[0-9A-Fa-f]{12}) (0|[1-9][0-9]{0,8})',
        command)
    if match is None:
        return False
    from wotlkbuddy.questing.potion_catalog import HEALTH_RANKS, MANA_RANKS
    return int(match[1]) <= 120 and int(match[2]) in (*HEALTH_RANKS, *MANA_RANKS)


# Seconds before the same key goes down again. Four thousandths were too few now and then: over 60 runs
# '/use 0 11' went wrong 8 times in 47, a slot without a double digit twice in 530.
SAME_KEY_AGAIN=.05


class KeyboardQuestInput:
    """Fixed slash commands typed through Windows SendInput (not Lua injection).

    The requested F/G key must be bound in WoW to *Interact with Target*.
    No keybinds or other WoW settings are modified by this driver.
    """
    def __init__(self, *, interact_key: str = 'f') -> None:
        if interact_key not in _INTERACT_KEYS:
            raise ValueError('Interact key must be f or g')
        self.keyboard = WindowsKeyboard()
        self.interact_key = interact_key
        self.native_hud_enabled = True
        self.linked_combat_memory = {}
        # Exact names from profile data are an acquisition hint, not authorization.
        self.defeated_corpses = {}
        self.finished_corpses = set()
        self.seen_kill_events = set()
        self.corpse_missing_since = {}
        self.retired_corpses = set()

    @property
    def linked_fight(self):
        return self.linked_combat_memory.get('fight')

    @linked_fight.setter
    def linked_fight(self,value):
        self.linked_combat_memory['fight']=value

    def wow_is_foreground(self) -> bool:
        return self.keyboard.wow_is_foreground()

    def emergency_stop_requested(self) -> bool:
        return self.keyboard.emergency_stop_requested()

    def _guard(self) -> None:
        if self.emergency_stop_requested() or not self.wow_is_foreground():
            raise LiveControlError('Escape pressed or WoW lost focus; input aborted')

    def _tap(self, code: int, *, shifted: bool = False, typing: bool = False) -> None:
        self._guard()
        if shifted:
            self.keyboard.key_down(_SHIFT)
        try:
            self.keyboard.key_down(code)
            try:
                real_sleep(0.005 if typing else 0.018)
            finally:
                self.keyboard.key_up(code)
        finally:
            if shifted:
                self.keyboard.key_up(_SHIFT)
        real_sleep(0.004 if typing else 0.012)

    def press_enter(self) -> None:
        """One Enter, for live/chat_sync.py: opens or closes the chat box."""
        self._tap(_ENTER)

    def show_available_trainer_services(self, state) -> None:
        """Enable the available-spells filter only in a verified trainer window."""
        if not state.trainer_open or state.player.dead or state.player.in_combat:
            raise LiveControlError('Cannot refresh filters outside a safe trainer window')
        self.chat("/run SetTrainerServiceTypeFilter('available',1)")
        self.chat("/run ExpandTrainerSkillLine(0)")

    def target_nearest_enemy(self) -> None:
        """One ordinary Tab press, never a typed /targetenemy macro.

        Callers verify the resulting target GUID, reaction, and eligibility
        through fresh telemetry rather than assuming Tab chose a safe mob.
        """
        self._tap(_TAB)

    def target_objective_name(self, name: str) -> bool:
        if not isinstance(name, str) or not _NPC_NAME.fullmatch(name):
            return False
        self.chat('/targetexact ' + name)
        return True

    def sync_kills(self, state: ClientTelemetry) -> None:
        from wotlkbuddy.questing.combat import creature_entry_from_guid
        for serial,guid,name in state.recent_kills:
            key=(serial,guid)
            if key in self.seen_kill_events:
                continue
            self.seen_kill_events.add(key)
            # A respawn may reuse a GUID; a new combat-log kill supersedes it.
            self.finished_corpses.discard(guid)
            getattr(self,'retired_corpses',set()).discard(guid)
            getattr(self,'corpse_missing_since',{}).pop(guid,None)
            getattr(self,'corpse_retry_after',{}).pop(guid,None)
            entry=creature_entry_from_guid(guid)
            if entry:
                self.defeated_corpses[guid]=(entry,name)
                self.note_death_time(guid,fresh=True)
                self.note_quest_corpse(guid,entry)

    def remember_defeated(self, state: ClientTelemetry) -> None:
        target = state.combat_target
        guid = state.player.target_guid
        self.sync_kills(state)
        if (guid and guid not in self.finished_corpses and guid not in getattr(self,'retired_corpses',())
                and target and target.entry_id > 0 and target.dead):
            self.defeated_corpses[guid] = (target.entry_id, state.player.target_name)
            self.note_death_time(guid)
            self.note_quest_corpse(guid, target.entry_id)
            while len(self.defeated_corpses) > 16:
                oldest = next((g for g in self.defeated_corpses
                               if g not in getattr(self, 'quest_corpses', ())),
                              next(iter(self.defeated_corpses)))
                self.defeated_corpses.pop(oldest)

    def note_death_time(self, guid, *, fresh=False):
        """When the kill was first seen: corpses despawn on a server timer."""
        died = getattr(self, 'corpse_died_at', None)
        if not isinstance(died, dict):
            died = self.corpse_died_at = {}
        if fresh or guid not in died:
            died[guid] = monotonic()
        while len(died) > 64:
            died.pop(next(iter(died)))

    def note_quest_corpse(self, guid, entry):
        """Remember, at the kill, that this corpse is what a quest needs.

        Live 20261220-043231: Ivar the Foul died, two slaves were fought, and
        the next cycle ate and drank, looted the slaves and walked a corridor
        before trying for the head; the corpse was gone. Which creature the
        quest wanted was only known while that hunt ran, so the corpse lost
        its priority the moment the fight ended.
        """
        named = getattr(self, 'named_objective', None)
        if (entry in (getattr(self, 'active_quest_entries', ()) or ())
                or (isinstance(named, tuple) and named and named[0] == entry)):
            quest = getattr(self, 'quest_corpses', None)
            if not isinstance(quest, set):
                quest = self.quest_corpses = set()
            quest.add(guid)

    def chat(self, command: str) -> None:
        if command == '/targetenemy':
            self.target_nearest_enemy()
            return
        allowed_work = re.fullmatch(
            r'/wbtwork (?:routes|patrol|reclaim|reclaimwait|ghostroute|clear) (?:0|[1-9][0-9]{0,3}) (?:0|[1-9][0-9]{0,3})', command) is not None or _PRIORITY_COMMAND.fullmatch(command) is not None
        allowed_combat = command in (
            '/targetenemy', '/targetlasttarget', '/targetlastenemy', '/cleartarget',
            '/wbthud show', '/wbthud hide',
            "/run SetTrainerServiceTypeFilter('available',1)", "/run ExpandTrainerSkillLine(0)",
            '/wbtphase idle', '/wbtphase hunt', '/wbtphase turnin',
            '/wbtphase quests', '/wbtphase train', '/wbtphase gear',
            '/wbtphase vendor',
            '/wbttravel clear', '/wbttravel enemies',
            '/wbttravel corpse', '/wbttravel firing', '/wbttravel deathrun',
            '/wbttravel planning', '/wbttravel retreat', '/wbttravel detour',
            '/wbttravel activityclear', '/wbttravel assess', '/wbttravel range',
            '/run RepopMe()', '/run RetrieveCorpse()', '/reload',
            '/cast Arcane Intellect', '/cast [target=player] Arcane Intellect',
            '/cast Frost Armor', '/cast Fireball', '/cast Frostbolt', '/cast Shoot', '/startattack', '/stopattack', '/cast Polymorph',
            '/cast Evocation', '/cast Mana Shield', '/cast [target=player] Remove Curse', '/cast Conjure Mana Gem',
            '/cast Ice Block', '/cast Ice Armor', '/cast Fire Ward', '/cast Frost Ward',
            '/cast Slow Fall', '/cast Teleport: Orgrimmar', '/cast Teleport: Undercity',
            '/cast Conjure Food', '/cast Conjure Water', '/stopcasting', '/stopspelltarget', '/cast Blizzard', '/cast Cone of Cold', '/cast Arcane Explosion', '/changeactionbar 1',
        ) or re.fullmatch(r'/run LootSlot\(([1-9]|1[0-6])\)', command) is not None
        allowed_npc_travel = (
            command.startswith('/wbttravel npc ') and
            len(command) <= len('/wbttravel npc ') + 64 and
            _NPC_NAME.fullmatch(command[len('/wbttravel npc '):]) is not None)
        allowed_goal = re.fullmatch(
            r'/(?:wbtgoal|wbtstatus (?:idle|hunt|turnin|quests|train|gear|vendor)) (0|[1-9][0-9]{0,5})', command) is not None
        allowed_consumable = re.fullmatch(
            r'/use (?:\[target=player\] )?[0-4] ([1-9]|[12][0-9]|3[0-6])', command) is not None
        # Explicit native First Aid commands; no arbitrary Lua or spell names.
        allowed_bandage = re.fullmatch(
            r'/wbtcraft (?:open|close|[1-9]|1[0-4])|/wbtbrew (?:open|close|[1-4] (?:[1-9]|1[0-9]|20))'
            r'|/wbtbuyvials (?:337[12]|17031) [1-9][0-9]{0,5} [1-9]|/wbtkeep [1-9][0-9]{0,5}(?:,[1-9][0-9]{0,5}){0,19}', command) is not None
        allowed_item_track = re.fullmatch(
            r'/wbttrack (0|[1-9][0-9]{0,5})', command) is not None or re.fullmatch(
            r'/wbtbuythread [1-9][0-9]{0,5} [1-9][0-9]{0,5} [1-9][0-9]{0,9}', command) is not None or re.fullmatch(
            r'/wbtbuygear [1-9][0-9]{0,5} [1-9][0-9]{0,7} 0x[Ff]130[0-9A-Fa-f]{12} (0|[1-9][0-9]{0,7})', command) is not None
        # Escort restart only: the addon abandons the journal entry whose
        # quest ID matches exactly, nothing else.
        allowed_item_track = allowed_item_track or re.fullmatch(
            r'/wbtabandon [1-9][0-9]{0,5}', command) is not None
        if (not allowed_work and not allowed_combat and not allowed_goal and
                not allowed_npc_travel and not allowed_item_track and
                not allowed_consumable and not allowed_bandage and
                not verified_potion_command(command) and
                command not in ('/run AcceptQuest()', '/run CompleteQuest()', COMPLETE_IF_READY, '/click QuestFrameCloseButton', '/click ClassTrainerFrameCloseButton', '/click MerchantFrameCloseButton', '/run CloseGossip()', '/run CloseTaxiMap()', '/run CloseLoot()') and
                not re.fullmatch(r'/run GetQuestReward\((0|[1-9]|1[0-2])\)', command) and
                not re.fullmatch(r'/run EquipItemByName\(([1-9][0-9]{0,7}),([1-35-9]|1[0-68]|2[0-3])\)', command) and
                not re.fullmatch(r'/wbtrepair [1-9][0-9]{0,7} [1-9][0-9]{0,6}|/wbtequip [0-4] (?:[1-9]|[12][0-9]|3[0-6]) [1-9][0-9]{0,7} (?:[1-35-9]|1[0-68])|/wbtequipconfirm [1-4] [1-9][0-9]{0,7} (?:[1-35-9]|1[0-68])', command) and
                not re.fullmatch(r'/run BuyTrainerService\(([1-9][0-9]{0,3}|10000)\)', command) and
                not re.fullmatch(r'/run UseContainerItem\(([0-4]),([1-9]|[12][0-9]|3[0-6])\)', command) and
                not re.fullmatch(r'/run SelectGossipOption\(([1-9]|[12][0-9]|3[0-2])\)', command) and
                not re.fullmatch(r'/run TakeTaxiNode\(([1-9][0-9]?|1[0-9]{2}|2[0-4][0-9]|25[0-6])\)', command) and
                not re.fullmatch(r'/run Select(?:GossipActiveQuest|ActiveQuest)\(([1-9]|[12][0-9]|3[0-2])\)', command) and
                not re.fullmatch(r'/click (?:GossipTitleButton|QuestTitleButton)([1-9]|[12][0-9]|3[0-2])', command) and
                not re.fullmatch(r'/click StaticPopup[1-4]Button1', command) and
                not re.fullmatch(r'/run Select(?:GossipAvailableQuest|AvailableQuest)\(([1-9]|[12][0-9]|3[0-2])\)', command) and
                not (command.startswith('/wbttalent ') and
                     re.fullmatch(r'[A-Za-z :]{1,48}',
                                  command[len('/wbttalent '):])) and
                not re.fullmatch(r'/run LearnTalent\(([1-3]),([1-9]|[1-3][0-9]|4[0-5])\)', command) and
                not re.fullmatch(r'/wbtcoords (?:-?[0-9]{1,6} ){2}-?[0-9]{1,6}(?: [0-9]{1,6})?',command) and
                not re.fullmatch(r'/wbtbag [0-4] (?:[1-9]|[12][0-9]|3[0-6]) [1-9][0-9]{0,7} [1-4] (?:0|[1-9][0-9]{0,7})',command) and
                command != '/wbtbar inspect' and
                not re.fullmatch(r'/wbtbar upgrade (?:[1-9]|10) [1-9][0-9]{0,9} [1-9][0-9]{0,9}',command) and
                not re.fullmatch(r'/wbtbar (?:clear|put) (?:[1-9]|10) [1-9][0-9]{0,9}',command) and
                not re.fullmatch(r'/wbtbar aux 1[12] [1-9][0-9]{0,9}',command) and
                not (command.startswith('/wbtability ') and
                     re.fullmatch(r'[A-Za-z :]{1,48}',
                                  command[len('/wbtability '):])) and
                not (command.startswith('/targetexact ') and
                     _NPC_NAME.fullmatch(command[len('/targetexact '):]))):
            raise ValueError('Only verified quest-targeting and fixed quest API commands are allowed')
        # Keyboard scan codes assume an English/US layout and chat not already open.
        # Validate the complete sequence before opening chat. A malformed
        # command must never leave a partially typed slash command behind.
        keys=[]
        for letter in command:
            if letter.isalpha() and letter.isascii():
                code, shifted = _LETTERS[letter.lower()], letter.isupper()
            elif letter in _DIGITS:
                code, shifted = _DIGITS[letter], False
            else:
                if letter not in _SPECIAL:
                    raise ValueError('Unsupported ASCII chat character')
                code, shifted = _SPECIAL[letter]
            keys.append((code,shifted))
        self._tap(_ENTER)
        previous=None
        for code,shifted in keys:
            if code==previous:
                real_sleep(SAME_KEY_AGAIN)
            self._tap(code, shifted=shifted, typing=True)
            previous=code
        self._tap(_ENTER)

    def set_phase_status(self, phase: str, quest_id: int = 0) -> None:
        if phase not in ('idle','hunt','turnin','quests','train','gear','vendor'):
            raise ValueError('Invalid native HUD phase')
        if type(quest_id) is not int or not 0<=quest_id<=999999:
            raise ValueError('Invalid native HUD quest ID')
        if not getattr(self,'native_hud_enabled',True):
            return
        self.chat(f'/wbtstatus {phase} {quest_id}')
        self._hud_distance=None
        self._hud_priority=None

    def set_navigation_status(self, kind: str,
                              target: str | None = None) -> None:
        """Update the addon HUD from a sourced travel destination.

        This is presentation-only. Never changes targeting, key bindings,
        Detour geometry, combat, or RGB telemetry.
        """
        if not getattr(self, 'native_hud_enabled', True):
            return
        if kind in ('clear', 'enemies', 'corpse', 'firing', 'deathrun', 'planning', 'retreat', 'detour'):
            if target is not None:
                raise ValueError('Fixed navigation status takes no target')
            self.chat('/wbttravel ' + kind)
            if kind=='clear':
                self._hud_distance=None
        elif kind == 'npc':
            if (not isinstance(target, str) or len(target) > 64
                    or _NPC_NAME.fullmatch(target) is None):
                raise ValueError('Invalid sourced NPC display name')
            self.chat('/wbttravel npc ' + target)
        else:
            raise ValueError('Unrecognized navigation HUD context')

    def set_activity_status(self, kind: str) -> None:
        if kind not in ('clear','assess','range'):
            raise ValueError('Invalid tactical HUD activity')
        if not getattr(self,'native_hud_enabled',True):
            return
        if getattr(self,'_tactical_activity','clear')==kind:
            return
        if self.wow_is_foreground() and not self.emergency_stop_requested():
            self.chat('/wbttravel '+('activityclear' if kind=='clear' else kind))
            self._tactical_activity=kind

    def set_priority_status(self, kind: str, yards: int | None = None) -> None:
        """A bounded priority reason and initial distance, never a movement order."""
        from wotlkbuddy.questing.activity_priority_hud import ACTIVITIES
        if kind != 'clear' and kind not in ACTIVITIES:
            raise ValueError('Invalid HUD priority kind')
        if yards is not None and (type(yards) is not int or not 0 <= yards <= 999999):
            raise ValueError('Invalid HUD priority distance')
        if not getattr(self, 'native_hud_enabled', True):
            return
        if self.wow_is_foreground() and not self.emergency_stop_requested():
            value=(kind,yards)
            if getattr(self,'_hud_priority',None)!=value:
                self.chat(f'/wbtpriority {kind} {yards if yards is not None else "unknown"}')
                self._hud_priority=value

    def set_work_status(self, kind: str, done: int = 0, total: int = 0) -> None:
        """Throttled stationary-work update; never send input from a timer thread."""
        if (kind not in ('routes','patrol','reclaim','reclaimwait','ghostroute','clear')
                or type(done) is not int or type(total) is not int
                or not 0 <= done <= 9999 or not 0 <= total <= 9999):
            raise ValueError('Invalid stationary work status')
        if not getattr(self,'native_hud_enabled',True):
            return
        now = monotonic()
        previous = getattr(self,'_work_status_kind',None)
        if previous == kind and (kind == 'clear' or
                now-getattr(self,'_work_status_at',0.) < 5.):
            return
        if self.wow_is_foreground() and not self.emergency_stop_requested():
            self.chat(f'/wbtwork {kind} {done} {total}')
            self._work_status_kind = kind
            self._work_status_at = now

    def set_navigation_destination(self, point) -> None:
        if getattr(self,'native_hud_enabled',True):
            coords=(round(point.x),round(point.y),round(point.z))
            if getattr(self,'_hud_distance',None) and self._hud_distance[0]==coords:
                return
            self.chat(f'/wbtcoords {coords[0]} {coords[1]} {coords[2]}')
            self._hud_distance=(coords,None,monotonic())

    def set_navigation_distance(self, point, position) -> None:
        if not getattr(self,'native_hud_enabled',True):
            return
        coords=(round(point.x),round(point.y),round(point.z))
        yards=round(point.distance_to(position))
        stamp=monotonic()
        last=getattr(self,'_hud_distance',None)
        if last and last[0]==coords and last[1] is not None:
            if last[1]==yards:
                return
            # Presentation only: keep destination changes and near arrival
            # immediate, otherwise coalesce small progress ticks.
            if yards>2 and (stamp-last[2]<1.5 or abs(last[1]-yards)<5):
                return
        self.chat(f'/wbtcoords {coords[0]} {coords[1]} {coords[2]} {yards}')
        self._hud_distance=(coords,yards,stamp)

    def learn_verified_talent(self, tree: int, index: int) -> None:
        """Spend exactly one previously verified class-specific talent point."""
        if not (type(tree) is int and 1 <= tree <= 3 and
                type(index) is int and 1 <= index <= 45):
            raise ValueError('Invalid talent tree or index')
        self.chat(f'/run LearnTalent({tree},{index})')

    def cast_action_spell(self, snapshot: ClientTelemetry, spell_id: int) -> None:
        """One verified normal keypress for an observed, ready spell action."""
        matching = [a for a in snapshot.action_spells
                    if a.spell_id == spell_id and a.usable and
                    a.cooldown_ms == 0 and a.in_range is True]
        if not matching:
            raise LiveControlError('Spell not verified and ready on the hotbar')
        # A player can deliberately have two identical copies on 1-0.
        # Both are the same observed spell ID, so selecting the lowest
        # physical bound slot is deterministic and safe. Never guess
        # between conflicting names for the same numeric spell ID.
        if len({action.name for action in matching}) != 1:
            raise LiveControlError('Conflicting names for same bound spell ID')
        chosen = min(matching, key=lambda action: action.slot)
        self._tap(_DIGITS[chosen.key])

    def cast_icy_veins(self, snapshot, spell_id):
        from wotlkbuddy.combat.mage_tactics import ready_icy_veins
        action=ready_icy_veins(snapshot)
        if action is None or action.spell_id!=spell_id:
            raise LiveControlError('Icy Veins readiness or binding changed')
        self._tap(_DIGITS[action.key])

    def shoot_wand(self):
        """Shoot sits on button 12 (the operator, 20261223); the addon reads only 1-10."""
        self._tap(_AUX_KEYS[12])

    def cast_blink(self, snapshot):
        from wotlkbuddy.combat.blink import ready_blink
        action=ready_blink(snapshot)
        if action is None:
            raise LiveControlError('Blink is no longer ready')
        self._tap(_DIGITS[action.key])

    def cast_counterspell(self, snapshot):
        from wotlkbuddy.combat.counterspell import ready_counterspell
        action=ready_counterspell(snapshot)
        if action is None:
            raise LiveControlError('Counterspell is no longer ready')
        self._tap(_DIGITS[action.key])

    def aim_blizzard(self, snapshot, action):
        from wotlkbuddy.combat.blizzard import BAR_SLOT, ready_blizzard
        if action is None or ready_blizzard(snapshot)!=action:
            raise LiveControlError('Blizzard is no longer ready')
        if action=='spellbook':
            key=_AUX_KEYS.get(BAR_SLOT.get(snapshot.player.guid))
            if key is not None:
                self._tap(key)
            else:
                self.chat('/cast Blizzard')
        else:
            self._tap(_DIGITS[action.key])

    def cast_frost_nova(self, snapshot: ClientTelemetry, spell_id: int) -> None:
        """Self-centered instant AoE; geometry is verified by the kite planner."""
        from wotlkbuddy.combat.frost_kite import nova_ready, nova_geometry, emergency_nova
        action=nova_ready(snapshot,self)
        # The emergency root is decided by the kite planner too. Re-checking
        # only the planned-retreat geometry here refused it, the error aborted
        # the whole defence every two seconds, and the mage died three times
        # casting nothing at full mana.
        if (action is None or action.spell_id!=spell_id
                or not (nova_geometry(snapshot,self) or emergency_nova(snapshot,self))):
            raise LiveControlError('Frost Nova readiness or retreat geometry not verified')
        self._tap(_DIGITS[action.key])

    def cast_fireball(self, snapshot: ClientTelemetry) -> None:
        """Use a fast bound bar key only when live addon verified Fireball there.

        Casting still goes through ordinary Win32 key input and WoW's normal
        GCD, castbar and spell-queue rules. No spell IDs or hotkeys are guessed.
        """
        if snapshot.fireball_key in _DIGITS:
            self._tap(_DIGITS[snapshot.fireball_key])
        else:
            raise LiveControlError(
                'Fireball is not verified on a digit-bound action button; '
                'will not type /cast Fireball. Check hotbar provisioning.')

    def interact(self) -> None:
        self._tap(_INTERACT_KEYS[self.interact_key])

    def sweep_turn_and_interact(self, *, seconds: float = _OBJECT_SWEEP_SECONDS,
                                taps: int = _OBJECT_SWEEP_TAPS) -> None:
        """One in-place turn with periodic interact taps.

        The interact key activates game objects only inside the facing
        cone, and facing is not in telemetry; sweeping a full turn while
        tapping aims the cone at any nearby object without needing to
        know the current heading."""
        self._guard()
        interact_code = _INTERACT_KEYS[self.interact_key]
        self.keyboard.key_down(_TURN_RIGHT)
        try:
            for _ in range(taps):
                real_sleep(seconds / taps)
                self._guard()
                self.keyboard.key_down(interact_code)
                real_sleep(0.018)
                self.keyboard.key_up(interact_code)
        finally:
            self.keyboard.key_up(_TURN_RIGHT)

