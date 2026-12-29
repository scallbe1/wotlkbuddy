"""The game's own window as a picture, for when the picture of the screen stands still.

Live 20261229-140149: the whole screen had not changed for an hour and a half, as it does with
the monitor off, while the game went on behind it. Its window can still be read by itself.
"""
import ctypes
import time
from functools import partial

SRCCOPY = 0x00CC0020
CLIENT_AND_FULL_CONTENT = 3     # PrintWindow: the client area only, as the compositor has it


class _Header(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('width', ctypes.c_int32), ('height', ctypes.c_int32),
                ('planes', ctypes.c_uint16), ('bits', ctypes.c_uint16), ('compression', ctypes.c_uint32),
                ('image', ctypes.c_uint32), ('xppm', ctypes.c_int32), ('yppm', ctypes.c_int32),
                ('used', ctypes.c_uint32), ('important', ctypes.c_uint32)]


def _libraries():
    from ctypes import wintypes as w
    user32, gdi32 = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
    for library, name, result, arguments in (
            (user32, 'GetClientRect', w.BOOL, [w.HWND, ctypes.POINTER(w.RECT)]),
            (user32, 'GetDC', w.HDC, [w.HWND]),
            (user32, 'ReleaseDC', ctypes.c_int, [w.HWND, w.HDC]),
            (user32, 'PrintWindow', w.BOOL, [w.HWND, w.HDC, w.UINT]),
            (gdi32, 'CreateCompatibleDC', w.HDC, [w.HDC]),
            (gdi32, 'CreateCompatibleBitmap', w.HBITMAP, [w.HDC, ctypes.c_int, ctypes.c_int]),
            (gdi32, 'SelectObject', w.HGDIOBJ, [w.HDC, w.HGDIOBJ]),
            (gdi32, 'BitBlt', w.BOOL, [w.HDC, *[ctypes.c_int]*4, w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD]),
            (gdi32, 'GetDIBits', ctypes.c_int, [w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p,
                                               ctypes.POINTER(_Header), w.UINT]),
            (gdi32, 'DeleteObject', w.BOOL, [w.HGDIOBJ]),
            (gdi32, 'DeleteDC', w.BOOL, [w.HDC])):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return user32, gdi32


def grab(window, printed):
    """(BGRA bytes, width, height) of the window's inside."""
    from ctypes import wintypes
    user32, gdi32 = _libraries()
    rect = wintypes.RECT()
    if not user32.GetClientRect(window, ctypes.byref(rect)) or rect.right < 1 or rect.bottom < 1:
        raise OSError('the game window has no inside to read')
    width, height = rect.right, rect.bottom
    source = user32.GetDC(window)
    memory = gdi32.CreateCompatibleDC(source)
    bitmap = gdi32.CreateCompatibleBitmap(source, width, height)
    try:
        before = gdi32.SelectObject(memory, bitmap)
        done = (user32.PrintWindow(window, memory, CLIENT_AND_FULL_CONTENT) if printed else
                gdi32.BitBlt(memory, 0, 0, width, height, source, 0, 0, SRCCOPY))
        gdi32.SelectObject(memory, before)
        header = _Header(ctypes.sizeof(_Header), width, -height, 1, 32)
        pixels = ctypes.create_string_buffer(width*height*4)
        if not done or gdi32.GetDIBits(memory, bitmap, 0, height, pixels, ctypes.byref(header), 0) != height:
            raise OSError('Windows gave no picture of the game window')
        return pixels.raw, width, height
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(window, source)


def draw_again(log, *, sleep=time.sleep):
    """Wake the monitor, and have the game start drawing again by putting its window away and back."""
    from wotlkbuddy.live.control import WindowsKeyboard
    from wotlkbuddy.live.self_update import wow_to_front, wow_window
    window = wow_window()
    if window is None:
        return
    from ctypes import wintypes as w
    user32 = ctypes.WinDLL('user32')
    user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
    user32.IsHungAppWindow.argtypes = [w.HWND]
    log('Waking the monitor, and minimizing and restoring WoW' + (
        '; Windows says WoW does not respond' if user32.IsHungAppWindow(window[0]) else ''))
    user32.PostMessageW(window[0], 0x0112, 0xF170, -1)      # WM_SYSCOMMAND, SC_MONITORPOWER, on
    user32.mouse_event(0x0001, 1, 0, 0, 0)                  # the mouse a hair to the right
    sleep(2.)
    user32.ShowWindow(window[0], 6)                         # SW_MINIMIZE
    sleep(2.)
    wow_to_front(WindowsKeyboard(), log)
    sleep(3.)


def pictures():
    """The two ways to read it: (name, function without arguments)."""
    from wotlkbuddy.live.self_update import wow_window
    window = wow_window()
    return () if window is None else (('its surface', partial(grab, window[0], False)),
                                      ('its printout', partial(grab, window[0], True)))
