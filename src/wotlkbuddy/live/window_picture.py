"""The game's own window as a picture, for when the picture of the screen stands still.

Live 20261229-140149: the whole screen had not changed for an hour and a half, as it does with
the monitor off, while the game went on behind it. Its window can still be read by itself.
"""
import ctypes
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


def pictures():
    """The two ways to read it: (name, function without arguments)."""
    from wotlkbuddy.live.self_update import wow_window
    window = wow_window()
    return () if window is None else (('its surface', partial(grab, window[0], False)),
                                      ('its printout', partial(grab, window[0], True)))
