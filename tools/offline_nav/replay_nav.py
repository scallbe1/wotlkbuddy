"""Offline Detour navigator over the realm's AzerothCore mmaps (Linux)."""
import ctypes
from wotlkbuddy.game.types import Vec3


class OfflineNav:
    def __init__(self, lib, mmaps, max_polys=0):
        self.lib = ctypes.CDLL(lib)
        n = self.lib.nav_init(mmaps.encode())
        if n <= 0:
            raise RuntimeError(f'nav_init failed: {n}')
        self.tiles, self.max_polys, self.calls = n, max_polys, 0

    def find_path(self, map_id, a, b, *args, **kw):
        self.calls += 1
        fa = (ctypes.c_float*3)(a.x, a.y, a.z)
        fb = (ctypes.c_float*3)(b.x, b.y, b.z)
        out = (ctypes.c_float*(3*512))()
        m = self.lib.nav_path(fa, fb, out, 512, self.max_polys)
        return [Vec3(out[3*i], out[3*i+1], out[3*i+2]) for i in range(m)]

    def nearest_point(self, map_id, p):
        fp = (ctypes.c_float*3)(p.x, p.y, p.z)
        out = (ctypes.c_float*3)()
        return Vec3(out[0], out[1], out[2]) if self.lib.nav_nearest(fp, out) else None
