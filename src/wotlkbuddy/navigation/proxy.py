"""Bounded JSON IPC for the optional 32-bit navigation helper.

Only the IPC exchange runs on a daemon thread. The questing thread retains
exclusive ownership of gameplay input. A failed exchange discards that
process and its response stream, never reusing partial or stale responses.
"""
from __future__ import annotations

from contextlib import suppress
import json
from math import isfinite
from pathlib import Path
from queue import Empty, Queue
import subprocess
from threading import Thread
from time import monotonic

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.lookout import LOOKOUT
from wotlkbuddy.navigation.ledges import CUT_OFF, Ledges, stands
from wotlkbuddy.navigation.lift_links import by_lift, lifts_on, off_the_edge, shorter_by_lift
from wotlkbuddy.navigation.realm_terrain import default_atlas
from wotlkbuddy.navigation.roads import along_road
from wotlkbuddy.navigation.deep_water import kept_out
from wotlkbuddy.navigation.seams import arrives, mended


class NavigationWorkerUnavailable(LiveControlError):
    """The current route cannot be verified because IPC failed."""


def _point(data):
    if data is None or len(data)!=3 or not all(isfinite(v) and abs(v)<=100000 for v in data):
        return None
    return Vec3(*data)


def exchange(proc, payload, result):
    try:
        if proc.poll() is not None or not proc.stdin or not proc.stdout:
            raise EOFError('worker is not running')
        proc.stdin.write(json.dumps(payload,separators=(',',':'))+'\n')
        proc.stdin.flush()
        line=proc.stdout.readline()
        if not line:
            raise EOFError('worker closed output')
        response=json.loads(line)
        if not isinstance(response,dict) or type(response.get('ok')) is not bool:
            raise ValueError('invalid response envelope')
        result.put((True,response))
    except (OSError,ValueError,EOFError) as exc:
        result.put((False,exc))


SPENT = {'questions': 0, 'trips': 0, 'seconds': 0., 'worker': 0.}    # this run; xp_log puts it in the details
BATCH = 200             # points in one trip
WAYS = 20               # ways in one trip: a long one takes a while


def ahead(nav, map_id, points=(), ways=()):
    """Have the answers ready before they are asked for one by one, where the helper can do that."""
    ask = getattr(nav, 'ask_ahead', None)
    if callable(ask):
        with suppress(OSError, RuntimeError, ValueError, LiveControlError):   # each question raises its own later
            ask(map_id, points, ways)


def near_way(nav):
    """find_path for somewhere close by: the mesh's own way, no thought of roads, lifts and ledges."""
    return nav.plain_path if hasattr(type(nav), 'plain_path') else nav.find_path


class Ground:
    """The walkable point nearest to one, and `ahead` for many of them at once."""

    def __init__(self, nav, map_id):
        self.nav, self.map_id = nav, map_id

    def __call__(self, point):
        return self.nav.nearest_point(self.map_id, point)

    def ahead(self, points):
        ahead(self.nav, self.map_id, points)


class NavigationProxy:
    _ledges = None

    def __init__(self, python32_exe: str | Path, dll: str | Path, *,
                 request_timeout: float = 8.0, restart_delay: float = 2.0):
        if not 0<request_timeout<=60 or not 0<=restart_delay<=60:
            raise ValueError('Invalid navigation watchdog timing')
        self._command=[str(python32_exe),'-m','wotlkbuddy.navigation.worker','--dll',str(dll)]
        self.completed_queries=0
        self._timeout=request_timeout
        self._restart_delay=restart_delay
        self._retry_at=0.
        self._proc=None
        self._thread=None
        self._closed=False

    def _start(self):
        if self._closed:
            raise NavigationWorkerUnavailable('Navigation proxy is closed')
        if monotonic()<self._retry_at:
            raise NavigationWorkerUnavailable('Navigation worker restarting after cooldown')
        try:
            self._proc=subprocess.Popen(self._command,stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,text=True,encoding='utf-8',bufsize=1)
        except OSError as exc:
            self._retry_at=monotonic()+self._restart_delay
            raise NavigationWorkerUnavailable('Navigation worker could not start') from exc

    def _discard(self):
        proc,self._proc=self._proc,None
        thread,self._thread=self._thread,None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.)
        except (OSError,subprocess.TimeoutExpired):
            # A still-running old worker must never be replaced in parallel.
            self._closed=True
        if thread is not None:
            thread.join(timeout=.25)
        if thread is None or not thread.is_alive():
            for stream in (proc.stdin,proc.stdout):
                if stream is not None:
                    with suppress(OSError):     # Ctrl-C ended the worker first; nothing left to flush
                        stream.close()

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._request({'op':'quit'},timeout=min(1.,self._timeout))
            except (NavigationWorkerUnavailable,RuntimeError):
                pass
        self._closed=True
        self._discard()

    def __enter__(self) -> NavigationProxy:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _request(self,payload,*,timeout=None):
        if self._closed:
            raise NavigationWorkerUnavailable('Navigation proxy is closed')
        if payload['op']!='quit':
            LOOKOUT.check()
        if self._proc is not None and self._proc.poll() is not None:
            self._discard()
        if self._proc is None:
            self._start()
        started=monotonic()
        result=Queue(maxsize=1)
        self._thread=Thread(target=exchange,args=(self._proc,payload,result),daemon=True)
        self._thread.start()
        try:
            ok,response=result.get(timeout=self._timeout if timeout is None else timeout)
        except Empty:
            ok,response=False,TimeoutError('worker response deadline expired')
        if not ok:
            self._discard()
            self._retry_at=monotonic()+self._restart_delay
            raise NavigationWorkerUnavailable(f'Navigation worker IPC interrupted: {response}')
        self._thread.join(timeout=.25)
        self._thread=None
        self.completed_queries += 1
        SPENT['trips']+=1
        SPENT['questions']+=len(payload.get('asks',(1,)))
        SPENT['seconds']+=monotonic()-started
        SPENT['worker']+=response.get('ms',0.)/1000
        if not response['ok']:
            raise RuntimeError(f"Navigation helper: {response.get('error','unknown error')}")
        return response.get('result')

    def ping(self) -> bool:
        return self._request({"op": "ping"}) == "pong"

    def find_path(self, map_id: int, start: Vec3, end: Vec3,
                  *, smooth: bool = True) -> list[Vec3]:
        """The way from start to end: along a known safe road, or the navmesh's."""
        near = Ground(self, map_id)

        def mesh(a, b):
            return self._known_path(map_id, a, b, smooth)

        def whole(a, b):
            path = mended(mesh, map_id, a, b)
            if not arrives(path, b):
                over = by_lift(lambda p, q: mended(mesh, map_id, p, q), near, map_id, a, b)
                if over is not None:
                    return over
            else:
                path = shorter_by_lift(lambda p, q: mended(mesh, map_id, p, q),
                                       near, map_id, a, b, path)
            if not stands(map_id, a):
                return path
            if self._ledges is None:
                self._ledges = Ledges()
            if arrives(path, b):
                if a.distance_to(b) > CUT_OFF:
                    self._ledges.settle(a)
                return path
            atlas = default_atlas()
            return self._ledges.off(mesh, near,
                                    (lambda x, y: atlas.height(map_id, x, y)) if atlas else lambda x, y: None,
                                    a, b, path)
        found = off_the_edge(near, along_road(map_id, start, end, whole) or whole(start, end), lifts_on(map_id))
        return kept_out(lambda a, b: mended(mesh, map_id, a, b), near, map_id, start, end, found)

    def plain_path(self, map_id: int, start: Vec3, end: Vec3) -> list[Vec3]:
        """The mesh's way or none; no search for a jump off a ledge (some 200 questions, 48 seconds)."""
        mesh = lambda a, b: mended(lambda p, q: self._known_path(map_id, p, q, True), map_id, a, b)
        return kept_out(mesh, Ground(self, map_id), map_id, start, end, mesh(start, end))

    def _known_path(self, map_id, start, end, smooth):
        """The mesh never changes: one way is asked for once.

        Live 20261229-221338: a way by lift asks 200 times for the same few stretches at the lifts, a
        plan compares dozens of ways, and three quests were given up after four minutes of planning.
        """
        known = self.__dict__.setdefault('_paths', {})
        key = map_id, start, end, smooth
        if key not in known:
            if len(known) >= 20_000:
                known.clear()
            known[key] = tuple(self._mesh_path(map_id, start, end, smooth))
        return list(known[key])

    def ask_ahead(self, map_id, points=(), ways=()):
        """Everything not known yet in as few trips as can be.

        Live 20261230-162956: 4,400 questions one by one took 42 seconds beside his body.
        """
        near, paths = self.__dict__.setdefault('_near', {}), self.__dict__.setdefault('_paths', {})
        spots = [((map_id, p), {"op": "nearest", "map_id": map_id, "point": [p.x, p.y, p.z]})
                 for p in dict.fromkeys(points) if (map_id, p) not in near]
        trips = [((map_id, a, b, True), {"op": "path", "map_id": map_id, "start": [a.x, a.y, a.z],
                                         "end": [b.x, b.y, b.z], "smooth": True})
                 for a, b in dict.fromkeys(ways) if (map_id, a, b, True) not in paths]
        if len(near) > 100_000 or len(paths) > 20_000:
            near.clear(), paths.clear()
        several = [asks[i:i+n] for asks, n in ((spots, BATCH), (trips, WAYS)) for i in range(0, len(asks), n)]
        for part in several:
            answers = self._request({"op": "many", "asks": [ask for _, ask in part]})
            for (key, ask), got in zip(part, answers):
                if not got.get('ok'):
                    continue            # asked again by itself, and its error raised there
                if ask['op'] == 'nearest':
                    near[key] = _point(got['result'])
                else:
                    paths[key] = tuple(Vec3(*p) for p in got['result'])

    def _mesh_path(self, map_id, start, end, smooth):
        data = self._request({"op": "path", "map_id": map_id,
                              "start": [start.x, start.y, start.z],
                              "end": [end.x, end.y, end.z], "smooth": smooth})
        return [Vec3(*point) for point in data]

    def nearest_point(self, map_id: int, position: Vec3) -> Vec3 | None:
        known = self.__dict__.setdefault('_near', {})
        key = map_id, position
        if key not in known:
            if len(known) >= 100_000:
                known.clear()
            known[key] = _point(self._request({"op": "nearest", "map_id": map_id,
                                               "point": [position.x, position.y, position.z]}))
        return known[key]

    def segment_clear(self, map_id: int, start: Vec3, end: Vec3) -> bool:
        """Short on-mesh clearance check delegated to the x86 Detour worker."""
        return self._request({"op": "segment", "map_id": map_id,
                              "start": [start.x, start.y, start.z],
                              "end": [end.x, end.y, end.z]}) is True

    def segment_detail(self,map_id,start,end):
        """Read-only diagnostic of a short native segment."""
        return self._request({"op":"segment_detail","map_id":map_id,
                              "start":[start.x,start.y,start.z],
                              "end":[end.x,end.y,end.z]})
