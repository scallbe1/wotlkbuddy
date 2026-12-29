"""The addon's frame, read from the game's memory instead of off the screen.

The addon keeps it in one Lua table of numbers (BEGIN MEMORY FRAME in its source). Such a table
lies in one piece, sixteen bytes to a number, and stays where it is until the interface reloads.
"""
import os
import struct
from time import monotonic, sleep as real_sleep

from wotlkbuddy.live.codec import MAX_PAYLOAD, checksum

SLOTS = 1160
MARKS = (187649984473771., 201326592123457., 90071992547401.)
HEAD = 6                    # slots before the text: marks, number, length, checksum
STRIDES = 16, 12, 24        # bytes from one number of a Lua table to the next
STILL = 1.5                 # seconds; the addon writes every 0.15 at the slowest, except while the game loads
CHUNK = 4 << 20
LOOK_AGAIN = 5.             # seconds between two searches
NOT_THERE = 120.            # and at the longest when it was never found: an older addon
_FIRST = struct.pack('<d', MARKS[0])


class NoFrame(Exception):
    pass


def numbers(raw, stride):
    return [n for (n,) in struct.iter_unpack(f'<d{stride-8}x', raw)]


def decode(raw, stride):
    """(frame number, text), or None when these bytes are no whole frame."""
    if len(raw) < SLOTS*stride:
        return None
    slots = numbers(raw[:SLOTS*stride], stride)
    if tuple(slots[:3]) != MARKS or slots[3] != slots[-1]:
        return None
    number, length, check = slots[3:HEAD]
    if not (0 < length <= MAX_PAYLOAD and number == int(number) and length == int(length)):
        return None
    try:
        text = b''.join(int(n).to_bytes(6, 'little') for n in slots[HEAD:HEAD+(int(length)+5)//6])[:int(length)]
    except (OverflowError, ValueError):     # caught in the middle of the next one
        return None
    return (int(number), text) if checksum(text) == check else None


def search(memory):
    """(address, bytes from one number to the next) of everything that looks like the table."""
    longest = SLOTS*max(STRIDES)
    for start, size in memory.regions():
        for offset in range(0, size, CHUNK):
            try:
                raw = memory.read(start+offset, min(CHUNK+longest, size-offset))
            except OSError:                 # given back in the meantime
                continue
            at = raw.find(_FIRST)
            while 0 <= at < CHUNK:
                for stride in STRIDES:
                    if raw[at+stride:at+stride+8] == struct.pack('<d', MARKS[1]):
                        yield start+offset+at, stride
                at = raw.find(_FIRST, at+1)


def open_game():
    from wotlkbuddy.game.win32 import ProcessMemory, list_processes
    games = list_processes()
    if len(games) != 1:
        raise NoFrame(f'{len(games)} WoW programs are running')
    return ProcessMemory(games[0].pid)


class AddonMemory:
    def __init__(self, *, connect=None, now=monotonic, sleep=real_sleep, log=None):
        self.connect, self.now, self.sleep, self.log = connect, now, sleep, log
        self.memory = self.place = None
        self.worked = False
        self.number, self.changed, self.next_search, self.wait = None, 0., 0., LOOK_AGAIN/2

    def frame(self):
        """(sequence, text) of the newest frame. NoFrame while the game loads or the addon has none."""
        if self.connect is None and os.name != 'nt':
            raise NoFrame('not on Windows')
        got = self.read() if self.place else None
        if got is None:
            self.find()
            got = self.read()
            if got is None:
                raise NoFrame('its place in memory is empty')
        if got[0] == self.number and self.now()-self.changed > STILL:
            got = self.newer(got[0], .4)
            if got is None:
                raise NoFrame('its last frame is old; the game may be loading')
        if got[0] != self.number:
            self.number, self.changed = got[0], self.now()
        return got[0] % 256, got[1]

    def newer(self, number, seconds):
        """The first frame with another number within these seconds, or None."""
        until = self.now()+seconds
        while self.now() < until:
            self.sleep(.02)
            got = self.read()
            if got is not None and got[0] != number:
                return got
        return None

    def read(self):
        """One whole frame from where the table is, or None; written anew while he reads, he reads again."""
        if self.place is None:
            return None
        address, stride = self.place
        for _ in range(4):
            try:
                raw = self.memory.read(address, SLOTS*stride)
            except OSError:
                return self.lose()
            if raw[:8] != _FIRST:
                return self.lose()
            got = decode(raw, stride)
            if got is not None:
                return got
            self.sleep(.004)
        return None

    def lose(self):
        self.place = None
        return None

    def find(self):
        if self.now() < self.next_search:
            raise NoFrame('not found in memory')
        started = self.now()
        self.wait = LOOK_AGAIN if self.worked else min(NOT_THERE, 2*self.wait)
        self.next_search = started+self.wait
        if self.memory is not None:
            self.memory.close()
            self.memory = None
        try:
            self.memory = (self.connect or open_game)()
            for self.place in list(search(self.memory)):
                # An interface that was reloaded leaves its old table behind; only the living one changes.
                before = self.read()
                if before is not None and self.newer(before[0], 1.):
                    if not self.worked:
                        self.say(f'Reading the addon from memory (found in {self.now()-started:.1f}s); '
                                 'the monitor may be off')
                    self.worked, self.next_search = True, 0.
                    return
        except OSError as exc:
            self.place = None
            raise NoFrame(str(exc)) from exc
        self.place = None
        raise NoFrame('not found in memory')

    def say(self, text):
        if self.log is None:
            from wotlkbuddy.live.console_log import log_console
            self.log = log_console
        self.log(text)
