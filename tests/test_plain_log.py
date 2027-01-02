"""The operator 20261227: 'pedantic crap in the log ... what the hell is a D-turn'."""
import re

import pytest

from wotlkbuddy.live import console_log
from wotlkbuddy.live.plain_log import PlainLog


@pytest.mark.parametrize('line', [
    'Calibrating D-turn using verified live facing (no forward movement)',
    'Calibrated turn direction=-1, rate=3.27 rad/s',
    'Cast pace: 1.8s from the last cast ending to this Frostbolt (the operator takes 0.2-0.5s): facing 0.6s',
    'Object awareness: 3 nearby objects, 2 confirmed hostile, 1 potential faction/template hostile, 0 passive ignored',
    'Reusing verified turn calibration: direction=-1, rate=3.27 rad/s',
    '    "cycle": 3,', '  }',
])
def test_measurements_are_for_the_details_only(line):
    assert PlainLog().line(line) is None


def test_the_start_of_a_run_says_only_what_he_does():
    """The operator 20261230: 'ugly and meaningless dialog', and 'you say "Going to town first" but then change your mind'."""
    log = PlainLog()
    said = [log.line(line) for line in (
        'Version 73c4c47', 'Newer version running; carrying on in 2s',
        'Reading the addon from memory (found in 1.5s); the monitor may be off',
        'What can lock this screen: the screen saver after 5 minutes, with a password',
        'Arlan, level 30, 47,383 of 47,400 XP',
        'Run start: a look at what he needs from a town before questing (attempt 1/3)',
        'Undead Mage 1-58: 5 quests to take in Thousand Needles, Stonetalon Mountains, Ashenvale',
        'Equipment durability: the most worn piece is at 80%; repair waits',
        'Run start: healing potions on hand are enough; no trip to town to restock or sell, only a merchant close by',
        "Lowest level first: 'Grimtotem Spying' (level 28) before handing in 'Alliance Relations'",
        "SELECTED: Quest priority: 'Grimtotem Spying' (5064); local work, level 28, journal progress 0%, "
        'objective distance 296.9y, profile step 31; finish nearby work before distant travel')]
    assert [s for s in said if s] == ['Bot started (version 73c4c47)', 'Arlan, level 30, 47,383 of 47,400 XP',
                                      "Working on 'Grimtotem Spying' (level 28), 296 yards away"]


@pytest.mark.parametrize('line,said', [
    ('Fight check for Thistlefur Avenger L24: TAKE: Thistlefur Avenger L24 (1 of at most 2) at 100% health, 83% mana',
     'Pulling Thistlefur Avenger level 24'),
    ('Defensive Frostbolt: observed target HP 583->382', 'Frostbolt hit: 583 to 382 health'),
    ('Emergency health potion: observed resource 210->523', 'Drank a potion: 210 to 523 health'),
    ('Healer in the fight: sheeping Thistlefur Shaman 0xF130000F54002DAA; killing Thistlefur Pathfinder '
     '0xF130000F56002DB7 first', 'Sheeping the healer Thistlefur Shaman; killing Thistlefur Pathfinder first'),
    ('Session supervising interruption: Return-to-NPC navigation stopped: Stopped for quest giver Gordo; resume completed quest next cycle', None),
    ('Waiting here for Gordo to walk past on his route; will talk to him when he arrives (once round takes about 7 min)',
     'Waiting for Gordo, who walks about and is not here now; his round takes about 7 min'),
    ('Route planner: a way round 38 yards of camp, 213 yards', 'Going round the enemies ahead, 213 yards'),
    ('Gordo has a quest for him ("Gordo\'s Task") and stands 59 yards from the way; stopping to pick it up',
     'Gordo, close by, has a quest: "Gordo\'s Task"'),
    ('Session supervising interruption: Defense lost player identity, telemetry or input focus', None),
    ('Priority 1 Stay alive: Recover corpse safely (verified death; starting corpse recovery)',
     'He is dead; going back to his body'),
    ('Priority 1 Stay alive: Escape critical danger (health 48%; potion 46 in the bags, cooling down; bandage in bags; '
     'attacker melee; root or control, back away)', 'In danger at 48% health'),
    ('On him now: Galak Mauler L27 21y, Galak Stormer L27 32y (casts)',
     'Fighting 2 at once: Galak Mauler (27), Galak Stormer (27)'),
    ('On him now: Galak Mauler L27 21y', None),
    ('Camp plan: 2 standing guard(s) [Galak Scout L25 guard 33y; Galak Windchaser L24 guard (wanders 5y) 45y], '
     '1 patrol(s) [Galak Windchaser L25 patrol 30y]; 0 on another floor', 'Ahead: 2 enemies and 1 patrol'),
    ('Fight check for Galak Scout L25: AVOID: 3 would come (at most 1): Galak Windchaser (17y from where he fights)',
     'Not pulling Galak Scout level 25: 3 enemies would come'),
    ('Quest 1431 completion verified by server_history; reward taken: 1,610 XP; gold and experience only (no reward panel)',
     'Handed in: 1,610 XP'),
    ('Session supervising interruption: NPC visit to Shan\'ti stopped: Terrain drop during turn (42.87 -> 40.81); '
     'fresh Detour replan required', 'Broke off and starting again: he got stuck'),
    ('Session supervising interruption: Encounter displacement retry budget exhausted; refresh objective next cycle',
     'Broke off and starting again: it took too long'),
    ('Quest decision: pickup from Control Console (4141), 3069.2y away; ranked reachable catch-up from profile quest '
     "discovery with server spawn verification; 'Samophlange' (level 14, 4 levels below him)",
     "Going to Control Console for 'Samophlange' (level 14, 4 levels below him), 3069 yards away"),
    ('CollectItem 5065 (Harpy Lieutenant Ring) inventory=3, journal=3/6', 'Collected Harpy Lieutenant Ring: 3 of 6'),
    ("SELECTED: Quest priority: 'Harpy Lieutenants' (875); nearby work, level 16 (2 levels below him), journal progress 50%, "
     'objective distance 27.2y, profile step 5; finish nearby work before distant travel (x); to do: Harpy Lieutenant Ring: 3/6',
     "Working on 'Harpy Lieutenants' (level 16, 2 levels below him): Harpy Lieutenant Ring: 3/6, 27 yards away"),
    ('Quest 5147 (Wanted - Arnak Grimtotem): 5 failed attempts in a row with no progress (last: nothing has changed for '
     '4 minutes); all his other work goes first until he levels', 'Leaving Wanted - Arnak Grimtotem for later: no progress for 4 minutes'),
    ('Error: WoW lost foreground; continuous session stopped', 'Stopped: WoW was not in front'),
    ('Error: No verified session character', 'Stopped by an error: No verified session character'),
    ('Something nobody thought of, 12.5y away', None),
    ("SELECTED: Quest priority: 'Grimtotem Spying' (5064); local work, level 28 (3 levels below him), journal progress 0%, "
     'objective distance 296.9y, profile step 31', "Working on 'Grimtotem Spying' (level 28, 3 levels below him), 296 yards away"),
    ("Ready to hand in: 'A New Ore Sample' (2 levels below him), 3301 yards away: after the work nearer by",
     "Ready to hand in: 'A New Ore Sample' (2 levels below him), 3301 yards away: after the work nearer by"),
    ('Hearthstone: casting (only 2 bag slots free, and a merchant is at the inn) at bag 0 slot 3; 633y would otherwise be walked',
     'Using the Hearthstone: only 2 bag slots free, and a merchant is at the inn'),
    ('Hearthstone: casting at bag 0 slot 3; 633y would otherwise be walked', 'Using the Hearthstone'),
    ('Vials: Jandia sells them; going there (156y)', 'Going to Jandia for potion vials, 156 yards away'),
    ('Flight travel: walk 829s; Freewind Post, Thousand Needles -> Camp Taurajo, The Barrens est. 763s, fare 430c; flying',
     'Flying is quicker: 763 seconds, 829 on foot'),
    ('Bags low (2 free); visiting merchant Innkeeper Abeqwa (11116), 1.2y from initial position; selected profile',
     'Going to Innkeeper Abeqwa to sell, 2 bag slots free, 1 yard away'),
    ('Session supervising interruption: No currently observed GameObject 190483 and no unvisited verified XML hotspots within 4000y',
     'Broke off and starting again: he found none left'),
])
def test_what_happens_is_said_in_ordinary_words(line, said):
    assert PlainLog().line(line) == said


def test_a_quiet_minute_says_what_is_still_going_on():
    clock = [0.]
    log = PlainLog(now=lambda: clock[0])
    assert log.line('Taxi booking: Crossroads, The Barrens to Freewind Post, Thousand Needles, live fare 408c') == 'Flying to Freewind Post'
    clock[0] = 59.
    assert log.line('Navigation goal: nothing for him') is None
    clock[0] = 61.
    assert log.line('Navigation goal: nothing for him') == 'Still flying to Freewind Post'
    assert log.line('Navigation goal: nothing for him') is None


def test_a_walk_and_a_repeat_are_said_once_in_a_while():
    clock = [0.]
    log = PlainLog(now=lambda: clock[0])
    walk = 'Action: navigating waypoint 3/38 XYZ (1.0,2.0,3.0) toward goal (4.0,5.0,6.0); {}y away'
    assert log.line(walk.format('371.7')) == 'Walking, 372 yards to go'
    assert log.line(walk.format('360.0')) is None and log.line('Icy Veins active') and log.line('Icy Veins active') is None
    clock[0] = 61.
    assert log.line(walk.format('60.0')) == 'Walking, 60 yards to go' and log.line('Icy Veins active')


def test_the_details_keep_everything(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(console_log, '_run_log', None)
    path = console_log.start_run_log(tmp_path, version='1', stamp='x', force=True)
    try:
        console_log.log_console('Calibrating D-turn using verified live facing')
        path = console_log.set_run_log_identity('Arlan', 'MAGE', 26) or path
        console_log.log_console('Defensive Frostbolt: observed target HP 583->382')
    finally:
        console_log.stop_run_log()
    said = open(path, encoding='utf-8').read()
    kept = (tmp_path/'details'/re.split(r'[\\/]', path)[-1]).read_text('utf-8')
    assert 'D-turn' not in said and 'Frostbolt hit: 583 to 382 health' in said
    assert 'D-turn' in kept and 'observed target HP 583->382' in kept
    assert 'D-turn' not in capsys.readouterr().err
    assert len(list((tmp_path/'details').iterdir())) == 1


def test_a_hand_in_at_an_object_and_a_quest_out_of_time_are_named():
    """Live 20270101-053606: Samophlange handed in at the console without a line, and 'he missed the lift' when the
    45 minutes for Apothecary Zamah had run out."""
    log = PlainLog()
    assert log.line('Quest 900 completion verified by server_history at the object; reward taken: 625 XP; '
                    'gold and experience only') == 'Handed in: 625 XP'
    assert 'its time ran out' in log.line('Session supervising interruption: Elevator delivery walk interrupted: '
                                          'Time ran out on the quest on the way')


def test_not_every_stop_on_a_way_with_a_lift_is_a_missed_lift():
    """Live 20270101-163018: 'he missed the lift' three times, for a patrol, a fight and the addon."""
    line = 'Session supervising interruption: Elevator delivery walk interrupted: '
    said = [PlainLog().line(line + why) for why in ('Unsafe encounter: rare/elite or stronger patrol near route; detour or defer',
                                                    'Elevator segment endpoint not confirmed')]
    assert 'lift' not in said[0] and 'he missed the lift' in said[1]


def test_a_walk_names_where_he_is_going_and_how_far_that_is():
    """Live 20270101-182339: 'Walking, 430 yards to go' seven times in a row was the next leg each time, of 3,000 yards."""
    clock = [0.]
    log = PlainLog(now=lambda: clock[0])
    leg = 'Action: navigating waypoint 3/38 XYZ ({},0.0,90.0) toward goal (400.0,0.0,90.0); 380.0y away'
    assert log.line('On the way to Control Console: XYZ (3000.0, 0.0, 90.0)') is None
    assert log.line(leg.format('20.0')) == 'Walking to Control Console, 2980 yards to go'
    clock[0] = 31.
    assert log.line(leg.format('200.0')) == 'Walking to Control Console, 2800 yards to go'
    log.line('Continuous quest cycle 5: refreshing journal and objectives')
    clock[0] = 62.
    assert log.line(leg.format('20.0')) == 'Walking, 380 yards to go'


def test_a_hand_in_names_the_quest():
    log = PlainLog()
    log.line("Resuming already-complete quest 'Samophlange' (quest 900); no additional combat")
    assert log.line('Quest 900 completion verified by server_history; reward taken: 625 XP; gold and experience only') == (
        "Handed in 'Samophlange': 625 XP")


def test_every_line_says_which_priority_it_belongs_to():
    """The operator 20270101: 'some expression in the powershell console to know what is being worked on and why'."""
    clock = [0.]
    log = PlainLog(now=lambda: clock[0])
    def said(text, seconds=40.):
        clock[0] += seconds
        return ' '.join((log.tagged(text) or '').split())
    walk = 'Action: navigating waypoint 3/38 XYZ (1.0,2.0,3.0) toward goal (4.0,5.0,6.0); 372.0y away'
    assert said('Version 73c4c47') == 'Bot started (version 73c4c47)'
    assert said("SELECTED: Quest priority: 'Harpy Lieutenants' (875); nearby work, level 16 (3 levels below him), journal progress 50%, "
                'objective distance 27.2y, profile step 5; finish nearby work (x); to do: retrieve Harpy Lieutenant Ring: 3/6; '
                'why: lowest level and nearest') == (
        "5 Quest Working on 'Harpy Lieutenants' (level 16, 3 levels below him): retrieve Harpy Lieutenant Ring: 3/6, "
        '27 yards away. Why this one: lowest level and nearest')
    assert said(walk) == '5 Quest Walking, 372 yards to go'
    assert said('Herbs: picked 2 Mageroyal; 7 in the bags') == '6 On the way Picked 2 Mageroyal'
    assert said('Defensive Fireball via verified action key 2') == '2 Combat Casting Fireball'
    assert said('Using verified conjured water item 2288 from bag 0 slot 2; HP 176/362, mana 641/1038') == '3 Must do Drinking: 641/1038 mana'
    assert said(walk) == '5 Quest Walking, 372 yards to go'
    assert said('Priority 4 Housekeeping: Learn flight path (Thunder Bluff, Mulgore) | start ~275 yd') == (
        '4 Housekeeping Going to learn the flight path of Thunder Bluff')
    assert said(walk) == '4 Housekeeping Walking, 372 yards to go'
    said('Continuous quest cycle 5: refreshing journal and objectives')
    assert said(walk) == '5 Quest Walking, 372 yards to go'
    assert said('Priority 1 Stay alive: Recover corpse safely (verified death)') == '1 Stay alive He is dead; going back to his body'
    assert said(walk) == '1 Stay alive Walking, 372 yards to go'
    said('Resurrecting 33.5y from corpse with 0 nearby potential attackers')
    assert said(walk) == '5 Quest Walking, 372 yards to go'


def test_what_is_over_is_not_still_going_on():
    """Live 20270101-194754: 'Still flying to Ratchet' two minutes after he landed there, waiting for a merchant."""
    clock = [0.]
    log = PlainLog(now=lambda: clock[0])
    def said(text, seconds=70.):
        clock[0] += seconds
        return ' '.join((log.tagged(text) or '').split())
    said("SELECTED: Quest priority: 'The Angry Scytheclaws' (905); nearby work, level 17, journal progress 0%, objective distance 9.0y")
    assert said('Quest 905 completion verified by server_history; reward taken: 1,250 XP; gold and experience only (x)') == (
        "5 Quest Handed in 'The Angry Scytheclaws': 1,250 XP")
    assert said('Priority 4 Housekeeping: Buy potions (mana) | start ~74 yd') == '4 Housekeeping Going to buy mana potions'
    assert said('Lizzarik has stopped 4 y away; walking up to him') == '4 Housekeeping Lizzarik has stopped 4 yards away; walking up to him'
    said('Waiting here for Lizzarik to walk past on his route; will talk to him when he arrives (once round takes about 17 min)')
    assert said('nothing he needs to read') == '4 Housekeeping Still waiting for Lizzarik'
    said('Taxi landing verified at Ratchet, The Barrens')
    assert not said('nothing he needs to read')


def test_it_says_why_he_does_not_take_the_escort_quest_yet():
    """Live 20270102-034742; the operator: 'we were trying to start the Kaya Flathoof quest but it didnt start'."""
    log = PlainLog()
    log.line('Visiting Kaya Flathoof (11856) via 22 Detour legs to XYZ (129.7, -342.5, 3.7)')
    assert log.line("Escort: 7 enemies live along the first 114 yards Kaya Flathoof walks; killing them before he takes 'Protect Kaya'") == (
        "Killing the 7 enemies along the first 114 yards Kaya Flathoof will walk; then he takes 'Protect Kaya'")
    assert log.walk((105., -328., 3.), 28.) == 'Walking, 28 yards to go'
    assert log.line("Escort: going back to Kaya Flathoof to take 'Protect Kaya'") == "Going back to Kaya Flathoof to take 'Protect Kaya'"
