"""Live 20261231-005712: in a small window every click on a quest object was refused."""
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_mouse import WorldObjectMouse


def mouse(width, height):
    went = []

    class Call:
        def __init__(self, do):
            self.do = do

        def __call__(self, *args):
            return self.do(*args)

    def rect(window, out):
        out._obj.right, out._obj.bottom = width, height
        return 1

    def screen(window, out):
        out._obj.x, out._obj.y = 100, 50
        return 1

    def owner(window, out):
        out._obj.value = 7
        return 1
    m = object.__new__(WorldObjectMouse)
    m.pid = 7
    m._user32 = NS(GetForegroundWindow=Call(lambda: 1), GetWindowThreadProcessId=Call(owner), GetClientRect=Call(rect),
                   ClientToScreen=Call(screen), SetCursorPos=Call(lambda x, y: went.append((x, y)) or 1))
    return m, went


@pytest.mark.parametrize('size', [(400, 300), (1920, 1080), (12000, 3000)])
def test_he_points_into_a_window_of_any_size(size):
    m, went = mouse(*size)
    m.move(.5, .6)
    assert went == [(100+size[0]//2, 50+int(size[1]*.6))]


def test_a_minimized_window_says_so():
    m, went = mouse(0, 0)
    with pytest.raises(LiveControlError, match='minimized'):
        m.move(.5, .6)
    assert not went
