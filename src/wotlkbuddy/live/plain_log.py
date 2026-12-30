"""What the operator reads: short lines in ordinary words, and nothing he cannot use.

The operator 20261227, on 'Calibrating D-turn using verified live facing' and
'Cast pace: 1.8s from the last cast ending': 'what the hell is a D-turn'. Forty
runs held 134,000 lines, nine in ten of them measurements. Those still go to
logs/details/ under the same file name, with the times, for finding faults.

SAY: (start of the line, what he reads); the first that matches wins. DETAILS: starts of
lines that go to the details only. A line neither knows is only tidied (TIDY).
"""
import re
from time import monotonic

REPEAT_SECONDS = 60.        # the same words again within this say nothing new
WALK_SECONDS = 15.          # between two 'yards to go'
SHORT_YARDS = 20.           # a walk not worth a line

DETAILS = re.compile("|".join(r"""
Calibrat|Reusing verified turn|Route metrics|Object awareness|Scanning upcoming|Navigation goal|World waypoint
Precise corner|Cast pace|Moving again|Defensive spell readiness|Defensive focus|Realm terrain|Realm catalog|Realm objective evidence
Journal coverage gap|Cross-profile journal|Cross-zone objective|Active journal audit|Global deferred|Lowest level first.*no objective steps
Quest decision|Quest priority|NOT SELECTED|Faction resolution|Guard watch|Elite avoidance|Data preflight|  \[OK\]
Gear [a-z ]+: keeping|Continuous quest cycle|NPC services and quest profile|Local quest sweep|Spawn-density|Spawn \d+ at
Detour |Retreat candidate|Exact-name acquisition|Target acquisition fallback|Tab cycle|Object-selected|Engaging verified
Corridor pull assessment|Preemptive hostile|Preemptive attack on|Reactive control:|Turning toward|Combat ready
Entrance |Target approach|At candidate spawn|Local firing approach|Required target|Fireball firing position|Watching moving
Hearthstone: not|Travel: walking|Water regeneration is|Food regeneration is|Water is healing|Swimming; defer|Resting for natural
Quick kill|Encounter corpse processed|Loot approach|Corpse (name )?selection|Corpse selected|Loot expired|Original objective kill
Creature \d+ credited|Quest journal objective|Active encounter|Incoming combat|Combat cleared|Verified combat ended|Defending against
Obstacle recovery|Backtrack|  (strafe|backward|forward)|No verified lateral|Rejecting ordinary|Alternate |Wall route|Continuous movement
Multi-relay|Navigation planning|Route planner|Long route|Checking local bypass|Passive ghost|Reclaim watch|Ghost |Assault evidence
Recorded verified death|Captured death|Quest \d+: (receiver|resuming|delivery)|Quest \d+ (receiver|delivery)|Delivery segment|NPC return path
GameObject|Distant camp|Local scan empty|KillMob entry \d+: live journal requires|No remembered enemy|No clear local|Enemies on the way are fought
Newer version running|Reading the addon from memory|What can lock|The screen saver |Map helper|World navigation stopped|Route interrupted|Fresh |Telemetry rate|Profile quest giver|Visiting |Target confirmed|Training (checked|priority)
Startup audit|Action bar|Talents|Run log file|Verified spare|No further verified|Bag audit|Pull geometry|Realm |Tiles
Fire Blast (to finish|chained)|Finishing |Quick Frostbolt|Follow-up|Frost retreat|Blink held|Frost Nova (held|kept|:)|Emergency escape held
Fight check: |Quest pull rejected|Camp guard|Clearing the camp first|Actual pull|Uncontrolled attacker|Priority enemy|Unresolved aggro|Aggro (recovery|during)
WoW in the background|Blocked active quest|Active profile quest|Hearthstone already|Emergency health potion: using|CollectItem
Collecting item|No new quest offers|Quest \d+: attempt|\d+ verified merchant|Conjuring|Confirmed |Restoring |Maintaining
Strategic travel|Flight travel|Town service travel|Object approach|Scanned hostile|Weaker corridor|Reactive crowd control confirmed
Scouted site|Current site|Checking offset|Resurrection search|Actively surveying|Arrived near|Running toward|No pre-reclaim|Reusing
Patrol contour|Camp planning|Watching \S.*for the moment|It stands apart|Encounter displacement|Replanning|Target \d+ moved
Health potion held|Controlled recovery|Corpse (held|still)|Rest: \d+ weaker|Eating and drinking|Mana \d+ covers|First Aid: best|First Aid ready
.* waits: finishing|Current goal|Run-start town visit|Restored recent|Screen saver|  \[WARN\] Static|Inspecting|Confirming binding|Equipment confirmed
Defensive \w+: no damage|Resurrection |Run start: every|Waiting for recovery|Encounter readiness|Target height|Pack detour|Alternate corridor|Geographic quest batch|Dismissing|Reward panel|Hearthstone: waiting
Changing approach|Low resources at startup|No verified training|Level \d+: checking|\S+ could not be selected|Direct mesh|.*merchant window closed|Local staging
.*no additional quest offers|.*verified no matching offer|.*saw progress panel|.*no acceptance confirmed|Unresolved, reach|Quest catch-up NOT|Quest sweep: .*skipped
Repeated terrain|Profile-selected|Partial mesh|No suitable|No loaded|No item-collection|No complete local|Essential training|Clearing nearby|Continuing toward
Quest \d+ completion verified.*no reward panel|Quest \d+: stage|Unsafe pack|Sheep-first|Taxi (travel|booking)|Icy Veins requested|Rooted First Aid: not now|Opening profile
Quest \d+: nothing else|Flight sweep waits|Trainer route|Potions first: none|Quest \d+ \[|.*planned from the realm data|Journal still|Checking|Connected floor|.*its item \d+
.*merchant option|Opportunistic|Retreating before|Actual|Elite exclusion|Short GameObject|Patrol moved|Patrol bend|Watching patrols|Isolated patrol|Linked pull|Aggro
Targeting |Food is healing|Preparing|Smooth|Restored|Polymorph recovery|Supply upkeep|Verified |No verified|Unverified|Finished|Bags: |Bounded|Current Item-source|Attacker (not yet|defeated)|Death transition|Own corpse|Critical health|Finished food|Session profile
""".strip().splitlines()))

SAY = tuple((re.compile(start), words) for start, words in (
    (r"SELECTED: Quest priority: (['\"].*?['\"]) \(\d+\).*? level (\d+).*?distance ([\d.]+)y", r'Working on \1 (level \2), \3 yards away'),
    (r"Active objective from profile: .*?journal=['\"](.*)['\"]", r'Objective: \1'),
    (r'KillMob entry \d+: live journal progress (\d+)/(\d+)', r'Killed \1 of \2'),
    (r'CollectItem \d+ inventory=(\d+), journal=(\d+)/(\d+)', r'Collected \2 of \3'),
    (r"(.*?): verified direct/chained profile quest (.*?) \(quest \d+\); accepting", r'Accepting \2 from \1'),
    (r"(.*?): selecting observed quest (.*?): /click.*", r'Accepting \2 from \1'),
    (r'.*(?:offer handled|no remaining eligible|checking quest offers|no verifiable offer|trainer window closed|selecting training gossip).*', None),
    (r'(?:Trainer (?:before|after|:)|Trainer: enabled|Service \d|Quest catch-up|Interacting with|Interact|Inventory priority|Probing|Live client|Item \d+: untagged).*', None),
    (r'Patrol (?:clear|out of sight after)|Waiting here for patrol|NPC (?:approach|retreat)|Obstacle bypass|Already at this|No eligible CollectItem', None),
    (r'Object quest giver .* outside sweep distance this cycle', None),
    (r'Fireball caused no|\w+ caused no observable|Defensive [\w ]+: did not go off', None),
    (r'Priority \d+ Get ready: (?:Check spells|Equip upgrades|Craft|Brew|Repair|Learn).*', None),
    (r'(\d+) live hostile\(s\) within ([\d.]+)y; resting to (\d+%) health / (\d+%) mana.*', r'Resting to \3 health and \4 mana: \1 enemies within \2 yards'),
    (r'Rest: (\d+) live hostile\(s\).*walking ([\d.]+)y.*', r'Walking \2 yards back to rest away from \1 enemies'),
    (r'Lowest level first: (.*?) \(level (\d+)\) before handing in.*', r'\1 (level \2) comes before the next hand-in'),
    (r'(\d+) cycles in a row ended at once; looking again in (\d+)s.*', r'Nothing he tried worked \1 times running; trying again in \2 seconds'),
    (r'Silenced: .*', 'Silenced: using the wand'),
    (r'Delivery encounter displacement recovery .*?original NPC ([^;]*); (.*)', r'Another way to \1: \2'),
    (r'Quest \d+: hand-in trip stopped \((.*)\); reward kept.*', r'The way to the hand-in did not work: \1'),
    (r'Quest \d+: his other work goes first for (\d+) minutes', r'Leaving this quest for \1 minutes'),
    (r'Quest \d+: he cannot do this one yet.*', 'He cannot do this quest yet; doing other work first'),
    (r'Quest \d+ completion verified.*reward taken: (.*?)(?: \(.*)?$', r'Handed in; reward: \1'),
    (r"(?:Vendor bag-space recovery complete): (\d+) -> (\d+) free slots; (\d+) stacks sold", r'Sold \3 stacks; \2 bag slots free'),
    (r'Hearthstone arrival verified.*', 'Arrived with the Hearthstone'),
    (r'Equipment repair confirmed: \S+ -> (\S+), .*', r'Repaired: gear at \1'),
    (r'Taxi landing at ([^;]*);.*', r'Landed at \1'),
    (r'Controlled First Aid: self.*?at HP (\S+)', r'Bandaging at \1 health'),
    (r'Controlled First Aid: observed HP (\d+)->(\d+)', r'Bandaged: \1 to \2 health'),
    (r'Quest \d+ \((.*?)\): \d+ failed attempts in a row.*?\(last: (.*?)\);.*', r'\1 keeps failing (\2); other work first'),
    (r'Trainer temporarily unreachable: .*', 'The trainer could not be reached; questing on'),
    (r'\d+ is moving away.*', 'It is moving away; following it'),
    (r'\d+ hits him from ([\d.]+) yards.*', r'It hits him from \1 yards; closing in'),
    (r'Patrol ahead: (.*?) (?:0x\S+ )?([\d.]+)y away.*', r'Patrol: \1 \2 yards away is coming; waiting to pull it as it comes'),
    (r'(.*?): offer not taken: (.*?);.*', None),
    (r'Camp ahead: (.*?) ([\d.]+)y away could see him.*', r'\1 could see him from there; keeping back'),
    (r'Priority 1 Stay alive: Escape critical danger \((.*?)(?:; attacker.*)?\)$', r'In danger: \1'),
    (r'Priority 1 Stay alive: Recover corpse.*', 'Going back to his body'),
    (r'Priority (?:2 Combat|3 Recover|5 Quest): .*', None),
    (r'Session supervising interruption: (?:corpse|defend|Only a verified living Mage).*', None),
    (r'Session supervising interruption: .*(?:died during combat|Defense lost player identity).*', 'He died'),
    (r'Frost Nova: verified.*', 'Frost Nova'),
    (r'Controlled recovery interrupted: .*health (\d+)->(\d+)', r'Bandaged: \1 to \2 health'),
    (r'Rooted First Aid: self-bandaging.*?at HP (\S+)', r'Bandaging at \1 health'),
    (r'Loot deferred: (.*?) [\d.]+y away; living hostile ([\d.]+)y.*', r'Leaving the loot of \1: an enemy stands \2 yards from the way there'),
    (r'First Aid: (.*?) stock \d+->(\d+).*', r'Made \1, \2 in the bags'),
    (r'Run start: visiting town.*', 'Going to town first: training, selling, potions'),
    (r'Equipment durability: the most worn piece is at (\d+%).*', r'His gear is at \1'),
    (r'Found (?:\w+ )?(.*?) \(item level.*?equipping.*', r'Putting on \1: better than what he wears'),
    (r'Pack control expired.*', 'The sheep wore off; sheeping it again'),
    (r'Combat interrupted route planning.*', 'Attacked while working out the way'),
    (r'Resurrecting ([\d.]+)y from corpse with (\d+).*', r'Coming back to life \1 yards from his body, \2 enemies near'),
    (r'First Aid cooldown.*', 'Waiting until he can bandage again'),
    (r'Priority \d+ [\w ]+: (.*?)(?: \(.*)?(?: \| start.*)?$', r'\1'),
    (r'Session supervising interruption: no_supported_objectives.*', 'Nothing left here that he can do now; looking further'),
    (r'Session supervising interruption: (?:Navigation stopped: )?(.*)', r'Starting this over: \1'),
    (r'Quest \d+: problem: (.*?); working on it again.*', None),
    (r'Fight check for (.*?): TAKE: .*?\((\d+) of at most \d+\) at (\d+%) health, (\d+%) mana', r'Pulling \1 (\2 in that fight) at \3 health and \4 mana'),
    (r'Fight check for (.*?): (?:AVOID|WAIT): (.*)', r'Not pulling \1: \2'),
    (r'Fight check for (.*?): CLEAR FIRST: .*?clear (.*? first.*)', r'Before \1: \2'),
    (r'Fight check for (.*?): REST: (.*)', r'Resting before \1: \2'),
    (r'Camp plan: .*?\[(.*?)\], \d+ patrol\(s\) \[(.*?)\].*', r'Ahead: \1; patrols: \2'),
    (r'Camp ahead: not walking on with \d+ in the way; pulling (.*?) from here.*', r'\1 is in the way; pulling it from here'),
    (r'Attacker verified: (.*?) \(entry.*?level=(\S+), HP=(\S+), rank=(\w+).*?player level=\d+, HP=(\S+), mana=(\S+)', r'Fighting \1, level \2 (\3 health); he has \5 health, \6 mana'),
    (r'Attacker verified: (.*?) \(entry.*?level=(\S+), HP=([^,]+).*', r'Fighting \1, level \2 (\3 health)'),
    (r'On him now: (.*)', r'On him: \1'),
    (r'(?:Casting|Defensive|Preemptive) (\w+(?: \w+)?) (?:\(\d+\) with|via) verified action key.*', r'Casting \1'),
    (r'Fireball impact verified after cast finished: HP (\d+)->(\d+)', r'Hit: \1 to \2 health'),
    (r'(?:Defensive )?(\w+(?: \w+)?): observed target HP (\d+)->(\d+)', r'\1 hit: \2 to \3 health'),
    (r'Emergency health potion: observed resource (\d+)->(\d+)', r'Drank a healing potion: \1 to \2 health'),
    (r'Blink past \d+: (.*); moved (\d+) yards', r'Blinked \2 yards away: \1'),
    (r'Reactive crowd control: Polymorph on.*', 'Sheeping one of them'),
    (r'Using verified conjured water.*?mana (\S+)', r'Drinking, mana \1'),
    (r'Using verified conjured food.*?HP ([^,]+).*', r'Eating, health \1'),
    (r'Finished water regeneration observation: HP (\S+), mana (\S+)', r'Done drinking: health \1, mana \2'),
    (r'Recovery complete.*', 'Rested'),
    (r'Encounter loot: (.*?) 0x\S+ .*', r'Looting \1'),
    (r'Wall/collision recovery (\S+):.*', r'Stuck on something; getting free (try \1)'),
    (r'Not moved at all.*', 'Still stuck; trying every direction'),
    (r'WoW lost focus; waiting up to (\d+)s.*', r'WoW is not in front; stopping in \1 seconds unless it comes back'),
    (r'Error: WoW lost foreground.*', 'Stopped: WoW was not in front'),
    (r'Realm catalog: accepting quest \d+ \((.*?)\) from (.*?);.*', None),
    (r'Local quest sweep: 0 .*', None),
    (r'Quest decision: pickup from (.*?) \(\d+\), (\S+)y away.*', r'Going to \1 for a quest, \2 yards away'),
    (r'Resuming already-complete quest (.*?) \(quest \d+\).*', r'Handing in \1'),
    (r'Hearthstone: casting.*', 'Using the Hearthstone'),
    (r'Selling verified non-quest item \S+ x(\d+).*', None),
    (r'Quest pull rejected.*', None),
    (r'Not stopping for .*', None),
))
WALKING = re.compile(r'Action: navigating waypoint .*?; ([\d.]+)y away')

JSON = re.compile(r'\s*(?:[{}\[\]]|"|-?[\d.]+,?$|(?:true|false|null),?$)')
TIDY = tuple((re.compile(find), put) for find, put in (
    (r'(?:Return-to-NPC |GameObject |Corpse vicinity )?[Nn]avigation stopped: |Unsafe encounter: |Backtracked but fresh Detour route unavailable: ', ''),
    (r'fight check: ', ''), (r'Remote camp transit has no meaningful verified prefix', 'no way found to the next place'),
    (r'No verified alternate corridor; reobserve patrols before retry', 'no way round the enemies there'),
    (r'Navmesh route does not reach the quest destination(?: \(partial path\))?', 'no complete way there'),
    (r'No safe (?:delivery|GameObject) detour(?: around observed pack)?', 'no safe way round the enemies'),
    (r'Fresh route returns to blocked corridor or snaps away from actual position', 'the only way is the one he got stuck on'),
    (r'Quest combat time budget exhausted', 'time to look at everything again'),
    (r'(?:Encounter|[\w-]+ encounter) (?:displacement )?re\w+ budget exhausted[^)]*', 'too many enemies in the way'),
    (r'independent pull window changed; reobserve', 'the enemies moved'),
    (r'Aggro persists but no exact living attacker could be verified', 'something attacks him and he cannot tell what'),
    (r'route enters known realm elite patrol; fresh detour route required', 'an elite patrol is on the way'),
    (r'realm elite patrol', 'elite patrol'), (r'; resume completed quest next cycle|; refreshing on next continuous cycle|; refresh objective next cycle', ''),
    (r',? ?(?:expected |exact )?(?:GUID )?0x[0-9A-Fa-f]{8,}', ''), (r' \((?:entry|quest|NPC) \d+\)', ''),
    (r'\(\d+ of \d+ (?:grid|nav)[^)]*\)', ''), (r'\b[Vv]erified |\bbounded |\bexact ', ''), (r'\bDetour ', ''),
    (r'\b(?:at |to |toward |from )?(?:actual |measured )?XYZ \([^)]*\)', ''), (r'\bnavmesh\b', 'map'),
    (r'(\d+)(?:\.\d+)?y\b', r'\1 yards'), (r'\bL(\d\d?)\b', r'level \1'), (r'\bHP\b', 'health'),
    (r'(\d+)\.\d+ yards', r'\1 yards'), (r'\b1 yards', '1 yard'), (r' {2,}', ' '), (r' ([;,.])', r'\1'),
))


class PlainLog:
    """One run's readable lines."""

    def __init__(self, now=monotonic):
        self.now, self.said, self.walked = now, {}, None

    def line(self, text):
        """The words for the operator, or None when this one is for the details only."""
        walking = WALKING.match(text)
        if walking:
            stamp = self.now()
            if float(walking[1]) < SHORT_YARDS:
                return None
            if self.walked is not None and stamp-self.walked < WALK_SECONDS:
                return None
            self.walked = stamp
            return f'Walking, {float(walking[1]):.0f} yards to go'
        if JSON.match(text):
            return None
        words = next((words and found.expand(words) for start, words in SAY if (found := start.match(text))), '')
        if words is None or not words and DETAILS.match(text):
            return None
        words = words or text
        for find, put in TIDY:
            words = find.sub(put, words)
        words = words.strip()
        stamp = self.now()
        if not words or stamp-self.said.get(words, -1e9) < REPEAT_SECONDS and not words.startswith('Casting '):
            return None
        self.said[words] = stamp
        return words[:1].upper()+words[1:]
