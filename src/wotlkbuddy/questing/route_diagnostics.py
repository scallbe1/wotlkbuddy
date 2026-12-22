"""Console visibility into synchronous Detour planning; no movement policy."""
from contextlib import contextmanager
from threading import Event, Thread
from time import monotonic


def xyz(point):
    return f'({point.x:.1f},{point.y:.1f},{point.z:.1f})'


QUIET_PLANNING_SECONDS = 1.0


@contextmanager
def planning_status(label, log, *, interval=5.0, quiet_below=QUIET_PLANNING_SECONDS):
    """Report a slow native query; say nothing about a fast one.

    Every Detour query printed 'movement paused' and a return time, which put
    twenty-nine lines of white coordinates on the console in a run where
    nothing was wrong -- the operator's reading of that wall was 'the bot doesn't know
    where to walk safely'. Silence is the honest signal for a query that
    answers in a tenth of a second; a slow one still speaks.
    """
    started=monotonic()
    stop=Event()
    def heartbeat():
        while not stop.wait(interval):
            log(f'Waiting on the mesh for {label}: {monotonic()-started:.1f}s elapsed; movement paused')
    worker=Thread(target=heartbeat,name='navigation-diagnostic',daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
        elapsed=monotonic()-started
        if elapsed>=quiet_below:
            log(f'Mesh query took {elapsed:.1f}s for {label}')


class DetourDiagnostics:
    def __init__(self,log):
        self.log=log
        self.started=monotonic()
        self.attempts=0
        self.rejections={}

    def reject(self,reason):
        # Counted, not printed: the summary at the end of the search says the
        # same thing once. Live 20261217-144900 spent 64 console lines on
        # per-candidate and per-rejection chatter that all repeated it.
        self.rejections[reason]=self.rejections.get(reason,0)+1

    def candidate(self,point,radius):
        self.attempts+=1

    def summary(self,accepted):
        details=', '.join(f'{reason} {count}' for reason,count in self.rejections.items()) or 'none'
        self.log(f'Navigation planning: {self.attempts} route(s) tried around the blockers, '
                 f'{accepted} usable ({details}) in {monotonic()-self.started:.1f}s')


def route_activity(frame):
    """Describe what the route thread is doing, including waits inside native calls."""
    stages = {
        'long_route': 'searching safe ground',
        'crowd_route': 'comparing routes around enemies',
        'plan_camp_access': 'checking camp approaches',
        'plan_floor_access': 'checking connected floors',
        'recover_height_staging': 'checking alternate elevations',
        'explore_required_approach': 'checking firing positions',
        'plan_recorded_passage': 'checking recorded paths',
        'plan_hunt_legs': 'checking navmesh paths',
        'run_route': 'following waypoints',
        'defend_against_aggro': 'defending',
        'consider_hearth': 'selecting travel method',
    }
    location = None
    stage = 'approaching spawn'
    while frame:
        if frame.f_globals.get('__name__', '').startswith('wotlkbuddy.'):
            name = frame.f_code.co_name
            location = location or f'{name} line {frame.f_lineno}'
            if name in stages:
                stage = stages[name]
                break
        frame = frame.f_back
    return f'{stage} ({location})' if location else stage


def watch_spawn_route(run):
    """Emit console-only diagnostics if a spawn approach goes quiet."""
    from contextvars import copy_context
    from functools import wraps
    import sys
    from threading import get_ident
    from wotlkbuddy.live.console_log import last_console_line, log_console

    @wraps(run)
    def watched(*args, **kwargs):
        goal, nav = kwargs['goal'], kwargs['nav']
        target = f"{getattr(goal, 'entry', '?')} at {xyz(goal)}"
        started, owner = monotonic(), get_ident()
        initial = getattr(nav, 'completed_queries', None)
        stop = Event()

        def report():
            previous = started
            while not stop.wait(1.):
                stamp = monotonic()
                if stamp - max(previous, last_console_line()) < 7:
                    continue
                activity = route_activity(sys._current_frames().get(owner))
                count = getattr(nav, 'completed_queries', None)
                queries = (f', {count-initial} navigation replies'
                           if isinstance(count,int) and isinstance(initial,int) else '')
                if not stop.is_set():
                    log_console(f'Spawn {target}: {activity}, {stamp-started:.0f}s elapsed{queries}')
                previous = stamp

        worker = Thread(target=copy_context().run, args=(report,), daemon=True,
                        name='spawn-route-status')
        worker.start()
        try:
            return run(*args, **kwargs)
        finally:
            stop.set()
            worker.join(timeout=.25)
    return watched
