"""What the operator reads. Only what SAY lists is shown; every line goes to logs/details/ as it was logged.

The operator 20261227: 'what the hell is a D-turn'. 20261230: 'your output needs to not sound like garbage'.
Until then a line nobody had thought of was shown as it was, and in 90 runs 384 kinds of them got through.
So a new log line is for the details until somebody writes here what it means to him.

SAY: (how the logged line starts, what he reads); the first that matches wins. The words are a template
for the match, or a function of it. None keeps a line quiet that a later row would have shown.
"""
import re
from math import dist
from time import monotonic

from wotlkbuddy.questing.activity_priority import TIERS

REPEAT_SECONDS = 60.        # the same words again within this say nothing new
SAME_THING_SECONDS = 300.   # nor does the same errand with another number of yards
WALK_SECONDS = 30.          # between two 'yards to go'
SHORT_YARDS = 20.           # a walk not worth a line
QUIET_SECONDS = 60.         # after this long without a line he reads what is still going on

WHY = tuple((re.compile(find, re.I), words) for find, words in (
    (r'same-map creature spawn', 'the one he hands it in to is on the other continent'),
    (r'no further verified ramp', 'he cannot find a way in'),
    (r'turned back three times', 'enemies on the way turned him back three times'),
    (r'budget exhausted|time exhausted|time limit|remaining time', 'it took too long'),
    (r'click at the object walked him', 'the click missed it'),
    (r'state after quest giver visit', 'something came up beside the quest giver'),
    (r'did not give the quest', 'he was not given the quest'),
    (r'target changed|refusing further', 'he lost his target'),
    (r'is it minimized', 'the WoW window is minimized'),
    (r'a camp he cannot fight', 'enemies he cannot beat stand in the way'),
    (r'nothing has changed for (\d+) minutes', r'no progress for \1 minutes'),
    (r'unexpected movement|terrain drop|did not rotate|disagrees|wall', 'he got stuck'),
    (r'elite patrol', 'an elite patrol is in the way'),
    (r'time ran out', 'its time ran out'),
    (r'nothing new in the quest log', 'he gets no further with it'),
    (r'elevator|vertical transport', 'he missed the lift'),
    (r'resource-gated|pack|encounter|patrol|aggro|corridor', 'too many enemies in the way'),
    (r'search incomplete|sites exhausted|no currently observed', 'he found none left'),
    (r'navmesh|path|route|geometry|mesh', 'no way there on the map'),
    (r'after targeting|not at his place|receiver search|unavailable', 'the one he needs is not there'),
    (r'conjure|supply|supplies|consum', 'he could not make food or water'),
    (r'no target|without confirmed damage|line of sight|range', 'he could not hit his target'),
    (r'combat|attacker|fight', 'a fight got in the way'),
    (r'movement|turn|terrain|stuck|facing', 'he got stuck'),
    (r'telemetry|addon|marker', 'no data from the addon'),
))


UNKNOWN = 'the reason is in the details log'


def why(reason):
    reason = reason.rpartition('Elevator delivery walk interrupted: ')[2]      # of the whole walk, seldom of the lift
    return next((found.expand(words) for find, words in WHY if (found := find.search(reason))), UNKNOWN)


def ahead(found):
    guards, patrols = int(found[1]), int(found[2])
    parts = [f'{n} {one if n == 1 else many}' for n, one, many in ((guards, 'enemy', 'enemies'), (patrols, 'patrol', 'patrols')) if n]
    return 'Ahead: ' + ' and '.join(parts) if parts else None


def on_him(found):
    names = re.findall(r'(?:^|, )(.*?) L(\d+) \d+y', found[1])
    return f'Fighting {len(names)} at once: ' + ', '.join(f'{name} ({level})' for name, level in names) if len(names) > 1 else None


def not_pulling(found):
    more = re.search(r'(\d+) would come', found[2])
    return f'Not pulling {found[1]}: ' + (f'{more[1]} enemies would come' if more else why(found[2]) if 'patrol' in found[2]
                                          else 'too strong right now')


def stopped(found):
    text = found[1].rstrip('.')
    if re.search(r'lost (?:foreground|focus)', text, re.I):
        return 'Stopped: Escape was pressed or WoW was not in front' if 'scape' in text else 'Stopped: WoW was not in front'
    return 'Stopped: Escape was pressed' if 'escape' in text.lower() else f'Stopped by an error: {text}'


TAG_WIDTH = 3+max(map(len, TIERS.values()))
RUN, AS_BEFORE = 0, None        # lines that belong to no priority; to whatever he is at


def table(*rows):
    """(pattern, words, priority): a row's own, or that of its section."""
    section, out = RUN, []
    for row in rows:
        if isinstance(row, tuple):
            out.append((re.compile(row[0]), row[1], row[2] if len(row) > 2 else section))
        else:
            section = row
    return tuple(out)


SAY = table(
    RUN,  # the run
    (r'Version ([0-9a-f]{7})$', r'Bot started (version \1)'),
    (r'Version of this folder', 'Bot started'),
    (r'Switch to WoW now', 'Switch to WoW now'),
    (r'WoW is not running', 'WoW is not running'),
    (r'(.+), level (\d+), ([\d,]+) of ([\d,]+) XP$', r'\1, level \2, \3 of \4 XP'),
    (r'XP this run: ([\d,]+) in ([\d.]+) hours \(([\d,]+) an hour\), .*? from (\d+) quests; level (\d+), ([\d,]+) of ([\d,]+)',
     r'So far: \1 XP in \2 hours (\3 an hour), quests handed in: \4. Level \5, \6 of \7 XP'),
    (r'A newer version is out', 'Updating the bot'),
    (r'WoW lost focus; waiting up to (\d+)s', r'WoW is not in front; stopping in \1 seconds'),
    (r'WoW is back in front', 'WoW is back in front'),
    (r'WoW stayed in the background', 'Stopped: WoW was not in front'),
    (r'Error: (.*)', stopped),
    (r'The bot stopped on a fault of its own', 'The bot crashed'),
    (r'No character on the screen', 'He is not in the game. Log in and the run carries on'),
    (r'Back in the game', 'Back in the game'),
    (r'The addon stopped reporting', 'No data from the addon; reloading the interface'),
    (r'The addon reports again', 'The addon works again'),
    (r'The addon still does not report', 'Still no data from the addon'),
    (r'(WoW does not answer typed commands\..*|Windows did not let the bot.*)', r'\1'),
    (r'  \[FAIL\] (.*)', r'Missing: \1'),
    (r'Level gained in combat: \d+ -> (\d+)', r'Level \1!'),
    5,  # quests
    (r"SELECTED: Quest priority: (['\"].*?['\"]) \(\d+\).*? level (\d+)(?: \((.*?)\))?,.*?distance ([\d.]+)y(?:(?!; to do: |; why: ).)*(?:; to do: (.*?))?(?:; why: (.*))?$",
     lambda m: f'Working on {m[1]} (level {m[2]}' + (f', {m[3]}' if m[3] else '') + ')' + (f': {m[5]}' if m[5] else '')
     + f', {m[4]} yards away' + (f'. Why this one: {m[6]}' if m[6] else '')),
    (r'(Ready to hand in: .*)', r'\1'),
    (r'(.* is handed in on the other continent; he takes it along when there is enough to do there)', r'\1'),
    (r'(.* has a time limit: it comes before everything else)', r'\1'),
    (r'(Time ran out on .*)', r'\1'),
    (r'Route planner: a way round \d+ yards of camp, (\d+) yards', r'Going round the enemies ahead, \1 yards'),
    (r'Waiting here for (.+) to walk past on his route.*about (\d+) min', r'Waiting for \1, who walks about and is not here now; his round takes about \2 min', AS_BEFORE),
    (r'(.+) has stopped (\d+) y away; walking up to him', r'\1 has stopped \2 yards away; walking up to him', AS_BEFORE),
    (r'Waiting here for (.+): he is (\d+) y away', r'Waiting for \1, \2 yards away', AS_BEFORE),
    (r'Quest plan: (.*)', r'\1'),
    (r'No quest left here that he can do', 'Leaving for the other continent'),
    (r'(.+ comes when one of these dies, about \d+ times in 100: .*)', r'\1'),
    (r'(.* has come; going to him, \d+ yards away)', r'\1'),
    (r'(.* is not here any more)', r'\1'),
    (r'(\d+) killed so far for (.*)', r'Killed \1 so far for \2, who has not come yet'),
    (r'KillMob entry \d+ \((.*?)\): live journal progress (\d+)/(\d+)', r'Killed \1: \2 of \3'),
    (r'CollectItem \d+ \((.*?)\) inventory=\d+, journal=([1-9]\d*)/(\d+)', r'Collected \1: \2 of \3'),
    (r'(.*?): journal progress \d+->(\d+)/(\d+)', r'\1: \2 of \3'),
    (r'Quest decision: pickup from (.*?) \(\d+\), ([\d.]+)y away(?:; .*?; (.+))?',
     lambda m: f'Going to {m[1]} for ' + (m[3] or 'a quest') + f', {m[2]} yards away'),
    (r"(.*?): verified direct/chained profile quest (.*?) \(quest \d+\); accepting", r'Accepting \2 from \1'),
    (r'(.*?): selecting observed quest (.*?): /click', r'Accepting \2 from \1'),
    (r"Handing in (['\"].*?['\"]) first: its receiver", r'Handing in \1'),
    (r'Resuming already-complete quest (.*?) \(quest \d+\)', r'Handing in \1'),
    (r'Quest \d+ completion verified.*reward taken: ([\d,]+ XP)?(?:; )?(gold and experience only|[^;(]*)',
     lambda m: 'Handed in' + (f': {m[1]}' if m[1] else '') + ('' if 'experience' in m[2] or not m[2].strip() else f', reward {m[2].strip()}')),
    (r'Quest \d+: hand-in trip stopped \((.*)\); ', lambda m: f'Could not hand it in yet: {why(m[1])}'),
    (r'Quest \d+ \((.*?)\): \d+ failed attempts in a row.*?\(last: (.*)\);', lambda m: f'Leaving {m[1]} for later: {why(m[2])}'),
    (r"Scouting for (['\"].*?['\"]): it counts from (\d+) yards", r'\1 counts from \2 yards away; he goes no farther in'),
    (r"Scouting for (['\"].*?['\"]): \d+ tries and not there", r'Could not get to the place for \1; his other quests first, for an hour or until he is a level higher'),
    (r"Scouting for (['\"].*?['\"]): all that is left", r'Going to the last place for \1'),
    (r'Session supervising interruption: (?:corpse|defend|Only a verified living|Character/telemetry|Defense lost|.*[Ee]scape pressed|.*lost fore)', None),
    (r'Session supervising interruption: .*Stopped for quest giver', None),
    (r'(.+) has a quest for him \((.+)\) and stands', r'\1, close by, has a quest: \2', 6),
    (r'Session supervising interruption: no_supported_objectives', 'None of his quests can be worked on from here; looking for the next one'),
    (r'Session supervising interruption: (.*)', lambda m: f'Broke off and starting again: {why(m[1])}'),
    (r'(\d+) cycles in a row ended at once; looking again in (\d+)s', r'\1 tries in a row came to nothing; waiting \2 seconds in case that changes, longer each time'),
    5,  # escorts
    (r'Escort .*?: accepted at (.*?), who starts', r'Escorting \1'),
    (r'Escort .*?: accepted; following (.*)', r'Escorting \1'),
    (r'Escort .*?: (.*?) is already on his way', r'Joining \1, who is already walking'),
    (r'Escort: (\d+) enemies live along the first (\d+) yards (.*?) walks; killing them before he takes (.*)',
     r'Killing the \1 enemies along the first \2 yards \3 will walk; then he takes \4'),
    (r'Escort: going back to (.*?) to take (.*)', r'Going back to \1 to take \2'),
    (r'Escort: clearing the way stopped', 'Done killing along the way; taking the quest now'),
    (r'Resting before he takes the escort', 'Resting, then he takes the quest'),
    (r'Escort: (.*?) is attacking (.*?); defending', r'\1 attacks \2; helping'),
    (r'Escort .*?: complete; (.*?) made it', r'\1 made it'),
    (r'Escort .*?: lost sight of (.*?);', r'Lost \1; starting the escort again'),
    (r'Escort .*? failed', 'The escort failed; starting it again'),
    AS_BEFORE,  # on the way
    (r'Flight travel: walk (\d+)s; (.*?)(?:,.*?)? -> (.*?)(?:, .*?)? est\. (\d+)s, .*; flying', r'Flying is quicker: \4 seconds, \1 on foot'),
    (r'Flight travel: walking [\d.]+y to .*? at (.*?)(?:,|$)', r'Going to the flight master at \1'),
    (r'Taxi booking: .*? to ([^,]*)', r'Flying to \1'),
    (r'Taxi landing (?:verified )?at ([^;,]*)', r'Landed at \1'),
    (r'Hearthstone: casting(?: \((.*?)\))?', lambda m: 'Using the Hearthstone' + (f': {m[1]}' if m[1] else '')),
    (r'Teleport: (.*?): saves about (\d+)s', r'Teleport to \1: \2 seconds quicker than walking'),
    (r'Teleport: (.*?): leaving a place', r'Teleport to \1: he cannot get on from here'),
    (r'Hearthstone arrival verified', 'Back at the inn'),
    (r'Teleport: (.*?): casting', r'Teleporting to \1'),
    (r'Elevator \d+: walking to its stop', 'Going to the lift'),
    (r'Elevator (?:level )?at z .*boarding|Elevator level', 'Getting on the lift'),
    (r'Elevator stopped at .*stepping off', 'Getting off the lift'),
    (r'Going to .*?, who sees the zeppelin off', 'Going to the zeppelin'),
    (r'Long route: searching', 'Working out the way'),
    (r'Wall/collision recovery', 'Stuck; getting free'),
    (r'Not moved at all', 'Still stuck; trying every direction'),
    4,  # town
    (r'Equipment durability \d+%: visiting repair vendor (.*?) \(', r'Going to \1 to repair his gear', 3),
    (r'Equipment repair confirmed', 'Gear repaired', 3),
    (r'Bags low \((\d+) free\); visiting merchant (.*?) \(\d+\), ([\d.]+)y', r'Going to \2 to sell, \1 bag slots free, \3 yards away', 3),
    (r'(?:Bags low|Explicit vendor sale).*?; visiting merchant (.*?) \(\d+\), ([\d.]+)y', r'Going to \1 to sell, \2 yards away', 3),
    (r'Vendor bag-space recovery complete: \d+ -> (\d+) free slots; (\d+) stacks sold', r'Sold \2 stacks; \1 bag slots free'),
    (r'Priority 4 \w+: Buy potions \((.*?)\)', lambda m: f'Going to buy {" and ".join(m[1].split(", "))} potions'),
    (r'Potion supply trip: (.*?) at ', r'Going to \1 for potions'),
    (r'Priority 4 \w+: Learn flight path \((.*?)(?:,.*)?\)', r'Going to learn the flight path of \1'),
    (r'Flightpath verified: (.*?)(?:,.*)?;', r'Learned the flight path of \1'),
    (r'Priority 4 \w+: Set hearthstone \((.*?)\)', r'Going to \1 to set the Hearthstone'),
    (r'Profile-selected Mage trainer: (.*?) \(', r'Going to the mage trainer, \1'),
    (r'Vials: (.*?) sells them; going there \((\d+)y', r'Going to \1 for potion vials, \2 yards away'),
    (r'\w+: (.*?) teaches (.*?); going there \((\d+)y', r'Going to \1 to learn \2, \3 yards away'),
    (r'Trainer purchase confirmed: (.*)', r'Learned \1'),
    (r'Learned (.*?) rank \d', r'Learned the talent \1'),
    (r'First Aid trainer purchased: (.*)', r'Learned \1'),
    (r'Armor bought: (.*?) for \d+c', r'Bought \1'),
    (r'Found (?:\w+ )?(.*?) \(item level.*?equipping', r'Putting on \1'),
    (r'.*?: hearthstone now bound to map \d+ \((.*?)\)', r'Hearthstone set to \1'),
    (r'(.*?): sells Runes of Teleportation; buying (\d+)', r'Buying \2 Runes of Teleportation'),
    4,  # herbs, potions, bandages, food
    (r'Herb trip: going to (.*?), ([\d.]+)y away', r'Going to pick herbs in \1, \2 yards away'),
    (r'Herbs: picked (\d+) (.*?);', r'Picked \1 \2', 6),
    (r'Herb trip: still needs (.*)', r'Gathering herbs for healing potions: \1'),
    (r'Herb trip: ten minutes brought (.*)', r'Enough herb picking: ten minutes brought \1'),
    (r'Potions: none left that heals enough; (.*)', r'No good healing potions left; \1'),
    (r'Alchemy: learned (.*)', r'Learned \1'),
    (r'.+: (.+) sells item \d+ for (\d+) copper; buying it there', r'Buying what the quest needs from \1 (\2 copper)'),
    (r'Alchemy: brewed (\d+) of \d+ (.*?); (\d+) in the bags', r'Brewed \1 \2; \3 in the bags'),
    (r'First Aid: (.*?) stock \d+->(\d+)', r'Made \1; \2 in the bags'),
    (r'Conjured (water|food): \d+->(\d+)', r'Made \1; \2 in the bags', 3),
    (r'Made a mana gem', 'Made a mana gem'),
    (r'Using verified conjured water.*?mana (\d+/\d+)', r'Drinking: \1 mana', 3),
    (r'Using verified conjured food.*?HP (\d+/\d+)', r'Eating: \1 health', 3),
    (r'Finished (?:water|food) regeneration observation: HP (\S+), mana (\S+)', r'Rested: \1 health, \2 mana', 3),
    (r'(?:Controlled|Rooted) First Aid: self.*?at HP (\S+)', r'Bandaging at \1 health', 3),
    (r'Controlled First Aid: observed HP (\d+)->(\d+)|Controlled recovery interrupted: .*health (\d+)->(\d+)',
     lambda m: (f'Bandaged: {m[1] or m[3]} to {m[2] or m[4]} health' if (m[1] or m[3]) != (m[2] or m[4])
                else 'The bandage was interrupted'), 3),
    2,  # fights
    (r'Camp plan: (\d+) standing guard\(s\) \[.*?\], (\d+) patrol', ahead),
    (r'Patrol ahead: (.*?) (?:0x\S+ )?([\d.]+)y away', r'Waiting for \1 to walk by'),
    (r'Fight check for (.*?): TAKE', r'Pulling \1'),
    (r'Fight check for (.*?): (?:AVOID|WAIT): (.*)', not_pulling),
    (r'Fight check for (.*?): CLEAR FIRST: .*; clear (.*?) first', r'Killing \2 first, then \1'),
    (r'Fight check for (.*?): REST', r'Resting before \1'),
    (r'\d+ live hostile\(s\) within [\d.]+y; resting to|Camp ahead: .*resting out of reach', 'Resting before the next fight', 3),
    (r'Rest: \d+ live hostile\(s\).*walking ([\d.]+)y', r'Walking back \1 yards to rest', 3),
    (r'Attacker verified: (.*?) \(entry.*?level=(\S+), HP=([^,]+)(?:.*player level=\d+, HP=(\S+), mana=(\S+))?',
     lambda m: f'Fighting {m[1]}, level {m[2]}, {m[3]} health' + (f'; he has {m[4].strip(",")} health, {m[5].strip(",")} mana' if m[4] else '')),
    (r'On him now: (.*)', on_him),
    (r'A wall stands between him and the target', 'There is a wall in between; going in to where he can see it'),
    (r'(\D.*?) is hitting him from', r'\1 attacks him'),
    (r'(.*?) cannot be seen from here and is not after him; fighting the sheeped (.*?) instead', r'No view of \1, and it has not noticed him; killing the sheeped \2 instead'),
    (r'Healer in the fight: sheeping (.*?) 0x\w+; killing (.*?) 0x\w+ first', r'Sheeping the healer \1; killing \2 first'),
    (r'(?:Casting|Defensive|Preemptive) (\w+(?: \w+)?) (?:\(\d+\) with|via) verified action key', r'Casting \1'),
    (r'Fireball impact verified after cast finished: HP (\d+)->(\d+)', r'Hit: \1 to \2 health'),
    (r'(?:Defensive )?(\w+(?: \w+)?): observed target HP (\d+)->(\d+)', r'\1 hit: \2 to \3 health'),
    (r'Silenced|No ready damage spell', 'Using the wand'),
    (r'Counterspell on (.*?): stopped', r'Counterspelled \1'),
    (r'Frost Nova: verified', 'Frost Nova'),
    (r'Arcane Explosion on (\d+)', r'Arcane Explosion on \1 enemies'),
    (r'Lost to (\d+) enemies together', r'Lost to \1 enemies at once; he will not pull them again while they stand together, at this level'),
    (r'(Cone of Cold on \d+|Fire Ward against|Frost Ward against)( .*)', r'\1\2'),
    (r'Blizzard on (\d+)', r'Blizzard on \1 enemies'),
    (r'Icy Veins active', 'Icy Veins'),
    (r'(Mana Shield|Ice Block) at (\d+)(?:/\d+)? health', r'\1 at \2 health'),
    (r'Frostbite froze it', 'It is frozen; backing away'),
    (r'Blink past .*; moved (\d+) yards', r'Blinked \1 yards away'),
    (r'Reactive crowd control: Polymorph on', 'Sheeping one of them'),
    (r'Pack control expired', 'The sheep woke up; sheeping it again'),
    (r'(Evocation|Mana gem): mana (\d+) to (\d+)', r'\1: \2 to \3 mana'),
    (r'Emergency (health|mana) potion: observed resource (\d+)->(\d+)', r'Drank a potion: \2 to \3 \1'),
    (r'Too many: (\d+) on him with (\d+) health left; running (\d+) yards', r'\1 on him and \2 health left: too many to beat; running away, \3 yards', 1),
    (r'(\d+) on him and no way out', r'\1 on him and nowhere to run; fighting here', 1),
    (r'Got away from them after (\d+) yards', r'Got away from them after \1 yards', 1),
    (r'Ran (\d+) yards and is still followed', r'Ran \1 yards and they still follow; fighting them here', 1),
    (r'Priority 1 Stay alive: Escape critical danger \(health (\d+%)', r'In danger at \1 health', 1),
    (r'\d+ is moving away .*not following', 'It is running; not following it to the others'),
    (r'\d+ is moving away', 'It is running; following it'),
    (r'Encounter loot: (.*?) 0x', r'Looting \1'),
    (r'Loot deferred: (.*?) [\d.]+y away; living hostile', r'Leaving the loot of \1: other enemies are too close'),
    (r'Loot deferred: no free bag', 'Not looting: his bags are full'),
    (r'Lost a fight to (.*), but he was already hurt when it began; ',
     r'Lost to \1, but he was already hurt when it began; rested, he fights it again'),
    (r'Lost a fight to (.*?) \(.*(at level \d+)', r'Lost to \1; not fighting it again \2'),
    1,  # death
    (r'Priority 1 Stay alive: Recover corpse', 'He is dead; going back to his body'),
    (r'Resurrection search 1/', 'Looking for a safe place to get up'),
    (r'Reclaim watch: ([1-9]\d*) nearby', r'Waiting beside his body: \1 near enough to attack him'),
    (r'In the deep ocean, where he dies of fatigue; swimming out of it, (\d+) yards', r'In the deep ocean, where he dies of fatigue: swimming out of it, \1 yards'),
    (r'Resurrecting at the quietest place, with (\d+)', r'Getting up at the quietest place there is, \1 near enough to attack him'),
    (r'Resurrecting [\d.]+y from corpse', 'Getting up'),
    (r'No safe resurrection yet', 'Enemies all around his body; waiting'),
)
WALKING = re.compile(r'Action: navigating waypoint \S+ XYZ \((.*?)\).*?; ([\d.]+)y away')
BOUND = re.compile(r'(?:On the way to (.*): XYZ|Visiting (.*?) \(\d+\) via \d+ Detour legs to XYZ|Ghost verified; approaching .*:) \((.*?)\)$')
TASK = re.compile(r'Going |He is dead')     # what the lines after it belong to as well
COUNTED = re.compile(r'Collected .*: \d+ of|Killed |.* comes when one of these dies')
TITLE = re.compile(r"(?:Resuming already-complete quest |SELECTED: Quest priority: )(.*?) \((?:quest )?(\d+)\)")
PAID = re.compile(r'Quest (\d+) completion verified')
SAME_THING = re.compile(r'Working on|Going |Waiting|Handing in [\'"]|Ahead|Resting|Walking back|Leaving')
DOING = re.compile(r'(?:Working on|Going to|Handing in|Flying to|Working out|Escorting|Looking for|Waiting for|Killing the)(?:(?!, [\d.]+ yards|, who| \(level).)*')
DONE = re.compile(r'Landed at|Handed in')        # that was it; nothing of it goes on
TIDY = tuple((re.compile(find), put) for find, put in (
    (r',? ?0x[0-9A-Fa-f]{8,}', ''), (r'\bL(\d\d?)\b', r'level \1'),
    (r'(\d+)\.\d+ yards', r'\1 yards'), (r'\b1 yards', '1 yard'), (r'\b(\S+), reward$', r'\1'),
))


def place(text):
    return tuple(map(float, text.split(',')))


class PlainLog:
    """One run's readable lines."""

    def __init__(self, now=monotonic):
        self.now, self.said, self.walked = now, {}, None
        self.doing, self.spoke, self.bound, self.titles = None, now(), None, {}
        self.task = self.tier = RUN         # the priority of what he is at, and of the last line

    def tagged(self, text):
        """line(), with what it belongs to in front: '2 Combat       Casting Fireball'."""
        words = self.line(text)
        return words and (f'{self.tier} {TIERS[self.tier]}' if self.tier else '').ljust(TAG_WIDTH)+words

    def line(self, text):
        """The words for the operator, or None when this one is for the details only."""
        words = self.words(text)
        if words:
            doing = DOING.match(words)
            self.doing = doing[0] if doing else None if DONE.match(words) else self.doing
        elif self.doing and self.now()-self.spoke >= QUIET_SECONDS:
            words, self.tier = f'Still {self.doing[0].lower()}{self.doing[1:]}', self.task
        if words:
            self.spoke = self.now()
        return words

    def walk(self, near, leg):
        """How far to where he is going; the next turn of the way is close enough to where he is."""
        name, goal = self.bound or (None, None)
        left = dist(near, goal) if goal else 0.
        return f'Walking to {name}, {left:.0f} yards to go' if left >= SHORT_YARDS else f'Walking, {leg:.0f} yards to go'

    def words(self, text):
        stamp = self.now()
        walking = WALKING.match(text)
        if walking:
            if float(walking[2]) < SHORT_YARDS or self.walked is not None and stamp-self.walked < WALK_SECONDS:
                return None
            self.walked, self.tier = stamp, self.task
            return self.walk(place(walking[1]), float(walking[2]))
        if bound := BOUND.match(text):
            self.bound = bound[1] or bound[2] or 'his body', place(bound[3])
        elif text.startswith('Escort: '):
            self.bound = None           # he stands by him already
        elif text.startswith('Continuous quest cycle'):
            self.bound, self.task = None, 5
        elif title := TITLE.match(text):
            self.titles[title[2]] = title[1]
        words, tier = next(((words and (words(found) if callable(words) else found.expand(words)), tier)
                            for start, words, tier in SAY if (found := start.match(text))), (None, None))
        if not words:
            return None
        for find, put in TIDY:
            words = find.sub(put, words)
        if (paid := PAID.match(text)) and paid[1] in self.titles:
            words = words.replace('Handed in', f'Handed in {self.titles[paid[1]]}', 1)
        if COUNTED.match(words):
            if self.said.get(words):
                return None         # no more of them than when he read it last
        same = bool(SAME_THING.match(words))
        key = re.sub(r'\d+', '', words) if same else words
        if (stamp-self.said.get(key, -1e9) < (SAME_THING_SECONDS if same else REPEAT_SECONDS)
                and not words.startswith('Casting ')):
            return None
        self.said[key] = stamp
        self.tier = self.task if tier is AS_BEFORE else tier
        if self.tier == 5 or self.tier and TASK.match(words):
            self.task = self.tier
        elif words == 'Getting up':
            self.task = 5
        return words[:1].upper()+words[1:]
