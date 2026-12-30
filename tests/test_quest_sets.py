"""The operator 20261227: 'Are these shredder pages going to be useful?'"""
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.live.quest_item_telemetry import Loose, parse_row, with_quest_items
from wotlkbuddy.questing import quest_sets as qs

PAGE, CHAPTER, LOST_PAGES = 16645, 16642, 6504


def state(*items, done=()):
    return NS(quest_items=tuple(Loose(0, n+1, item, 1, 62) for n, item in enumerate(items)), merchant_open=False,
              dialog=None, quest_completions=tuple((q, True) for q in done),
              player=NS(guid='me', in_combat=False, dead=False))


@pytest.fixture(autouse=True)
def the_lost_pages_wanted(monkeypatch, request):
    from wotlkbuddy.questing import group_quests
    if 'not_done' not in request.node.name:
        monkeypatch.setattr(group_quests, 'is_group_quest', lambda quest: False)


def test_pages_of_a_quest_not_done_are_all_sold_and_nothing_is_made(monkeypatch):
    pressed, now = [], state(PAGE, PAGE+1, PAGE+2, PAGE+3, PAGE+4)
    qs.make_quest_items(cap=lambda: now, driver=NS(chat=pressed.append), log=print, sleep=lambda _: None)
    assert pressed == [] and len(qs.spare_pieces(now)) == 5


def test_four_pages_become_a_chapter(monkeypatch):
    monkeypatch.setattr(qs, '_told', {})
    now, said, pressed = [state(PAGE, PAGE+1, PAGE+2, PAGE+3, PAGE+4)], [], []

    def chat(command):
        pressed.append(command)
        now[0] = state(CHAPTER, PAGE+4)
    for _ in range(2):
        qs.make_quest_items(cap=lambda: now[0], driver=NS(chat=chat), log=said.append, sleep=lambda _: None)
    assert pressed == ['/use 0 1']
    assert said == ['Shredder Operating Manual - Chapter 1: made from its pieces',
                    'Shredder Operating Manual - Chapter 2: 1 of 4 pieces in the bags']


def test_only_pages_he_no_longer_needs_are_spare():
    spare = [i.slot for i in qs.spare_pieces(state(PAGE, PAGE, PAGE+1))]
    assert spare == [2]                                                 # the same page again
    assert [i.slot for i in qs.spare_pieces(state(CHAPTER, PAGE, PAGE+4))] == [2]
    assert len(qs.spare_pieces(state(PAGE, PAGE+4, done=(LOST_PAGES,)))) == 2
    assert qs.spare_pieces(state(4242, 4242)) == () and qs.spare_pieces(NS()) == ()


def test_the_quest_is_fetched_once_all_three_chapters_are_made():
    assert qs.all_made(LOST_PAGES, state(CHAPTER, CHAPTER+1, CHAPTER+2))
    assert not qs.all_made(LOST_PAGES, state(CHAPTER, CHAPTER+1)) and not qs.all_made(1, state(CHAPTER))


def test_the_row_is_read_and_a_bad_one_ignored():
    assert parse_row('QB\t0:3:16645:1:62,4:1:16642:1:0') == (Loose(0, 3, 16645, 1, 62), Loose(4, 1, 16642, 1, 0))
    assert parse_row('QB\t') == () and parse_row('QB\t0:3:16645') is None and parse_row('QB\t0:3:1:1:1,0:3:2:1:1') is None
    seen = []
    with_quest_items(lambda data, sequence: seen.append(data))(b'A\t1\nZ\t1\n', 1)
    assert seen == [b'A\t1\nZ\t1\n']


@pytest.mark.skipif(shutil.which('lua5.1') is None, reason='no Lua 5.1')
def test_lua_lists_the_loose_quest_items():
    source = (Path(__file__).resolve().parents[1]/'addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua').read_text()
    block = source.split('-- BEGIN QUEST ITEMS\n')[1].split('-- END QUEST ITEMS')[0]
    script = '''local CAPACITY, payloadBytes = 6894, 0
local function appendLine(line) print(line) end
UnitAffectingCombat = function() return false end
GetContainerNumSlots = function(bag) return bag == 1 and 4 or 0 end
GetContainerItemLink = function(bag, slot) return slot ~= 2 and 'item:'..(16640+slot)..':0' or nil end
GetContainerItemInfo = function(bag, slot) if slot ~= 2 then return 'texture', 1, slot == 4 end end
GetItemInfo = function(link) if link == 0 then return nil end
    return 'known', link, 1, 1, 0, link == 'item:16641:0' and 'Weapon' or 'Quest', '', 1, '', '', 62 end
'''+block
    out = subprocess.run(['lua5.1', '-'], input=script, capture_output=True, text=True, check=True).stdout
    assert out == 'QB\t1:3:16643:1:62\n'


BLOOD_SHARD, AGAMAGGAN = 5075, 5052


def shards(monkeypatch, done, level=28, race='Scourge', quests=(), item=BLOOD_SHARD):
    """Mangletooth's one quest (5052), his endless trades for the same shards, and one for each side."""
    import xml.etree.ElementTree as ET
    from wotlkbuddy.questing import quest_items
    node = lambda q, special=0, level=21, mask=690: ET.fromstring(
        f'<Quest id="{q}" level="{level}" raceMask="{mask}" classMask="0"><Requirements SpecialFlags="{special}" StartItem="0"/>'
        f'<Objectives><Objective type="collect_item" entry="{BLOOD_SHARD if q > 100 else q}" count="1" name="x"/></Objectives></Quest>')
    records = {5052: node(5052), 5042: node(5042, special=1), 7: node(7, mask=1101), 8: node(8), 9: node(9, level=60)}
    monkeypatch.setattr(quest_items, '_CATALOG', [NS(records=records)])
    s = state(item, done=done)
    s.quests, s.resources, s.player.level = quests, NS(race_token=race, class_token='MAGE'), level
    return [i.item for i in qs.left_over(s)]


def test_what_a_quest_he_has_done_asked_for_is_sold(monkeypatch):
    """The operator 20261228: 'what are all these blood shards for, we should sell them if we dont need them'"""
    assert shards(monkeypatch, done=(AGAMAGGAN,)) == [BLOOD_SHARD]
    assert shards(monkeypatch, done=(1,)) == []                                     # still to do
    assert shards(monkeypatch, done=(1,), level=40) == [BLOOD_SHARD]                # far below him by now
    assert shards(monkeypatch, done=(1,), level=40, quests=(NS(quest_id=AGAMAGGAN),)) == []
    assert shards(monkeypatch, done=()) == []                                       # what he has done is not known


def test_quest_items_for_later_and_unknown_ones_stay(monkeypatch):
    assert shards(monkeypatch, done=(1,), item=9) == [] and shards(monkeypatch, done=(1,), item=4242) == []
    assert shards(monkeypatch, done=(1,), item=8) == []
    assert shards(monkeypatch, done=(1,), item=7) == [7]                            # the other side's quest
    assert shards(monkeypatch, done=(1,), item=PAGE) == []
