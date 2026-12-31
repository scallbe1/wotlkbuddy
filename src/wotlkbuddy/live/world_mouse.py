"""Foreground-only WoW mouse actions for verified 3-D game objects.

Does not guess world-to-screen camera projection. A bounded cursor probe looks
for the exact in-game WorldFrame tooltip of a memory-observed GO template ID;
only then can one ordinary right click occur, and quest credit is rechecked.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from time import sleep as real_sleep

from wotlkbuddy.live.control import LiveControlError


class _Point(ctypes.Structure):
    _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG)]


class _Rect(ctypes.Structure):
    _fields_ = [('left', wintypes.LONG), ('top', wintypes.LONG),
                ('right', wintypes.LONG), ('bottom', wintypes.LONG)]


@dataclass(frozen=True)
class ClientRectangle:
    left: int
    top: int
    width: int
    height: int


class WorldObjectMouse:
    """Native mouse position/click, same foreground WoW process exclusively."""

    def __init__(self, *, pid: int):
        if not isinstance(pid, int) or pid <= 0:
            raise ValueError('Explicit WoW PID required for world interaction')
        if os.name != 'nt':
            raise OSError('WoW world mouse interaction is Windows-only')
        self.pid = pid
        self._user32 = ctypes.WinDLL('user32', use_last_error=True)
        u=self._user32
        u.GetForegroundWindow.argtypes=[]
        u.GetForegroundWindow.restype=wintypes.HWND
        u.GetWindowThreadProcessId.argtypes=[
            wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype=wintypes.DWORD
        u.GetClientRect.argtypes=[wintypes.HWND,ctypes.POINTER(_Rect)]
        u.GetClientRect.restype=wintypes.BOOL
        u.ClientToScreen.argtypes=[wintypes.HWND,ctypes.POINTER(_Point)]
        u.ClientToScreen.restype=wintypes.BOOL
        u.SetCursorPos.argtypes=[wintypes.INT,wintypes.INT]
        u.SetCursorPos.restype=wintypes.BOOL
        u.GetCursorPos.argtypes=[ctypes.POINTER(_Point)]
        u.GetCursorPos.restype=wintypes.BOOL
        u.mouse_event.argtypes=[
            wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,wintypes.DWORD,
            ctypes.c_size_t]
        u.mouse_event.restype=None

    def _client(self) -> ClientRectangle:
        u=self._user32
        u.GetForegroundWindow.restype = wintypes.HWND
        window=u.GetForegroundWindow()
        if not window:
            raise LiveControlError('No foreground WoW window during mouse interaction')
        owning=wintypes.DWORD()
        u.GetWindowThreadProcessId.argtypes=(wintypes.HWND,
                                              ctypes.POINTER(wintypes.DWORD))
        u.GetWindowThreadProcessId(window, ctypes.byref(owning))
        if owning.value != self.pid:
            raise LiveControlError('Foreground window PID is not target WoW PID')
        rect=_Rect()
        origin=_Point(0,0)
        if not u.GetClientRect(window,ctypes.byref(rect)):
            raise LiveControlError('Cannot read WoW client rectangle')
        if not u.ClientToScreen(window,ctypes.byref(origin)):
            raise LiveControlError('Cannot resolve WoW client screen origin')
        width=rect.right-rect.left
        height=rect.bottom-rect.top
        # Any size will do: every place in it is a fraction. Live 20261231-005712 a window
        # under 640x480 was refused, and no quest object could be clicked.
        if width <= 0 or height <= 0:
            raise LiveControlError(f'The WoW window shows no picture ({width}x{height}); is it minimized?')
        return ClientRectangle(origin.x,origin.y,width,height)

    def move(self, x: float, y: float) -> None:
        """Move cursor to a normalized point in the real game client area."""
        if not .12 <= x <= .88 or not .16 <= y <= .84:
            raise ValueError('Object probe outside safe WorldFrame scan area')
        box=self._client()
        px=box.left+int(box.width*x)
        py=box.top+int(box.height*y)
        if not self._user32.SetCursorPos(px,py):
            raise LiveControlError('Could not move cursor to game world')

    def orbit_view(self, pixels: int) -> None:
        """Small left-button camera drag, never right-button character steering."""
        if type(pixels) is not int or not 20<=abs(pixels)<=160:
            raise ValueError('Camera orbit must be a bounded horizontal drag')
        self._drag_view(pixels,0)

    def tilt_view(self, pixels: int) -> None:
        """Bounded vertical camera adjustment, with no character steering."""
        if type(pixels) is not int or not 20<=abs(pixels)<=100:
            raise ValueError('Camera pitch must be a bounded vertical drag')
        self._drag_view(0,pixels)

    def _drag_view(self, dx: int, dy: int) -> None:
        self.move(.5,.45)
        u=self._user32
        u.mouse_event(0x0002,0,0,0,0)
        try:
            real_sleep(.05)
            self._client()
            u.mouse_event(0x0001,dx & 0xffffffff,dy & 0xffffffff,0,0)
            real_sleep(.10)
        finally:
            u.mouse_event(0x0004,0,0,0,0)

    def right_click(self) -> None:
        """Click at last probed position; caller already verified GO hover."""
        self._click(left=False)

    def left_click(self) -> None:
        """Resolve a verified quest-item ground-target cursor at the same GO."""
        self._click(left=True)

    def _click(self, *, left: bool) -> None:
        box=self._client()
        p=_Point()
        if not self._user32.GetCursorPos(ctypes.byref(p)):
            raise LiveControlError('Could not verify mouse cursor position')
        frac_x=(p.x-box.left)/box.width
        frac_y=(p.y-box.top)/box.height
        if not (.12 <= frac_x <= .88 and .16 <= frac_y <= .84):
            raise LiveControlError('Mouse cursor moved outside safe game world')
        # SendInput is used by WindowsKeyboard for keys. The 3.3.5a client
        # supports the standard user32 mouse_event right-button pair.
        # Never press when the previous world tooltip proof is missing.
        u=self._user32
        u.mouse_event(0x0002 if left else 0x0008,0,0,0,0)
        try:
            real_sleep(.07)
        finally:
            u.mouse_event(0x0004 if left else 0x0010,0,0,0,0)


def world_mouse_probe_points():
    """Center-first bounded scan; no click until two exact WorldFrame hovers."""
    # Most interactable nearby props are in the central/lower WorldFrame.
    # Stay out of action bars, player portraits, minimap and telemetry HUD.
    # Once he faces the object (live/face_point.py) it sits on the centre
    # line, lower the closer it is: a fine column there finds small props
    # (a book on a table) that the coarse grid steps over.
    column=tuple((x,round(y/100,2)) for x in (.5,.47,.53) for y in range(42,85,3))
    initial=((.5,.56),(.5,.66),(.43,.61),(.57,.61),
             (.43,.72),(.57,.72),(.5,.45),*column)
    grid=tuple((x,y) for y in (.38,.50,.62,.74,.82)
               for x in (.24,.34,.44,.54,.64,.74,.83))
    return tuple(dict.fromkeys((*initial,*grid)))


# The game tooltip of the object hovered a moment ago fades out over about a
# second after the cursor leaves it, still shown and still naming it. Two
# frames right after a move can therefore name the object while the cursor
# already rests past it. Live 20261220-045740 and -122215: the right click at
# the Corpse Laden Boat opened nothing and he ended up 45 yards out in the
# lake; the click had gone to the water behind the boat.
HOVER_HOLD_SECONDS = 1.5


def hovered(state, name):
    return (getattr(state, 'mouse_world_name', '') or '').casefold() == name.casefold()


def steady_hover(state, name, *, fresh, hold=HOVER_HOLD_SECONDS):
    """Still naming the object after a pause longer than a tooltip fade-out."""
    state = fresh(state, hold)
    if not hovered(state, name):
        return state, False
    state = fresh(state, .15)
    return state, hovered(state, name)
