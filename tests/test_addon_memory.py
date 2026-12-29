"""The operator, 20261229: 'I tend to turn the monitor off, the state of the monitor should not matter'."""
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from wotlkbuddy.live import addon_memory as am, capture
from wotlkbuddy.live.codec import checksum

ADDON = Path(__file__).resolve().parents[1]/'addons'/'WotLKBuddyTelemetry'/'WotLKBuddyTelemetry.lua'
TEXT = bytes(range(1, 256))*9+b'the end'


def table(number, text=TEXT, stride=16):
    """The Lua table as it lies in memory."""
    slots = [*am.MARKS, number, len(text), checksum(text)]
    slots += [int.from_bytes(text[i:i+6], 'little') for i in range(0, len(text), 6)]
    slots += [0]*(am.SLOTS-1-len(slots))+[number]
    return b''.join(struct.pack('<d', n)+b'\3'*(stride-8) for n in slots)


class Game:
    """Its memory: an old table, marks alone, and the living one, which the addon writes anew."""

    def __init__(self):
        self.t, self.number, self.runs, self.closed, self.at = 0., 7, True, 0, 9000
        self.old = table(3)

    def close(self):
        self.closed += 1

    def regions(self):
        yield 0x10000, 100000

    def read(self, address, size):
        raw = bytearray(100000)
        raw[1000:1000+len(self.old)] = self.old
        raw[40000:40024] = b''.join(struct.pack('<d', m) for m in am.MARKS)
        if self.at:
            new = table(self.number)
            raw[self.at+20000:self.at+20000+len(new)] = new
        if self.runs:
            self.number += 1
        address -= 0x10000
        return bytes(raw[address:address+size])

    def sleep(self, seconds):
        self.t += seconds

    def addon(self):
        return am.AddonMemory(connect=lambda: self, now=lambda: self.t, sleep=self.sleep, log=lambda _: None)


def test_the_living_table_is_found_among_old_ones():
    game = Game()
    addon = game.addon()
    first, second = addon.frame(), addon.frame()
    assert addon.worked and first[1] == second[1] == TEXT and first[0] != second[0]


def test_a_frame_that_stands_still_is_a_loading_screen_and_a_reload_is_found_again():
    game = Game()
    addon = game.addon()
    addon.frame()
    game.runs = False
    addon.frame()                               # the same one twice within a moment is nothing
    game.t += 5.
    with pytest.raises(am.NoFrame):
        addon.frame()
    game.runs = True
    addon.frame()
    game.at = 12000                             # /reload: the table is somewhere else now
    game.old = bytes(len(game.old))
    assert addon.frame()[1] == TEXT


def test_a_table_caught_half_written_is_no_frame():
    whole = table(8)
    assert am.decode(whole, 16) == (8, TEXT)
    for torn in (whole[:-16]+table(9)[-16:], whole[:208]+struct.pack('<d', 1.5)+whole[216:], whole[:500]):
        assert am.decode(torn, 16) is None
    assert am.decode(table(8, stride=24), 24) == (8, TEXT)


def test_with_an_older_addon_the_screen_is_read(monkeypatch):
    game = Game()
    game.at = None
    addon = game.addon()
    monkeypatch.setattr(capture, '_memory', addon)
    assert capture.from_memory() is None
    game.at = 9000
    assert capture.from_memory() is None        # not searched for at every frame
    game.t += am.NOT_THERE
    monkeypatch.setattr(capture, '_parse_verified', lambda sequence, text: (sequence, text))
    assert capture.from_memory()[1] == TEXT
    game.runs = False
    capture.from_memory()
    game.t += 5.
    with pytest.raises(capture.TransientFrameUnavailable):
        capture.from_memory()                   # and from now on never the picture


@pytest.mark.skipif(shutil.which('lua5.1') is None, reason='lua5.1 not installed')
def test_the_addon_writes_what_is_read_here(tmp_path):
    source = ADDON.read_text(encoding='utf-8')
    block = source.split('-- BEGIN MEMORY FRAME')[1].split('-- END MEMORY FRAME')[0]
    script = tmp_path/'frame.lua'
    script.write_text('--'+block+'''
local text = {}
for round = 1, 9 do for b = 1, 255 do text[#text + 1] = string.char(b) end end
local data, sum = table.concat(text) .. 'the end', 0
for i = 1, #data do sum = (sum + i * string.byte(data, i)) % 65536 end
publishInMemory(41, string.rep('x', 6894), 6894, 1)
publishInMemory(42, data, #data, sum)
assert(#memoryFrame == MEMORY_SLOTS)
for i = 1, MEMORY_SLOTS do print(string.format('%.0f', memoryFrame[i])) end
''', encoding='utf-8')
    out = subprocess.run(['lua5.1', str(script)], capture_output=True, text=True, check=True).stdout.split()
    raw = b''.join(struct.pack('<d', float(n))+bytes(8) for n in out)
    assert am.decode(raw, 16) == (42, TEXT)
