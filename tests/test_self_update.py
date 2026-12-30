"""The operator 20261227: 'If you did that then I would save time'."""
import subprocess
from types import SimpleNamespace as NS

import pytest

from wotlkbuddy.live import self_update as su


def shell(root, *words):
    return subprocess.run(['git', '-C', str(root), '-c', 'user.name=t', '-c', 'user.email=t@t', *words],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(root, text):
    (root/'bot.py').write_text(text)
    shell(root, 'add', '.')
    shell(root, 'commit', '-qm', text)
    return shell(root, 'rev-parse', 'HEAD')


@pytest.fixture
def repos(tmp_path):
    home, his = tmp_path/'home', tmp_path/'his'
    home.mkdir()
    shell(home, 'init', '-q', '-b', 'main')
    first = commit(home, 'one')
    subprocess.run(['git', 'clone', '-q', str(home), str(his)], check=True, capture_output=True)
    return home, his, first


def test_a_newer_version_is_seen_and_pulled(repos):
    home, his, first = repos
    assert not su.newer_version(his, first)
    second = commit(home, 'two')
    assert su.newer_version(his, first)
    assert su.pull(his, lambda _: None)
    assert shell(his, 'rev-parse', 'HEAD') == second
    assert not su.newer_version(his, second)


def test_his_own_changes_are_kept_and_the_bot_still_runs(repos):
    home, his, first = repos
    commit(home, 'two')
    (his/'bot.py').write_text('mine')
    said = []
    assert not su.pull(his, said.append)
    assert (his/'bot.py').read_text() == 'mine' and 'Could not update' in said[0]


def test_own_commits_ahead_of_main_are_not_a_newer_version(repos):
    home, his, first = repos
    commit(home, 'two')
    assert not su.newer_version(his, commit(his, 'mine'))


def test_started_again_after_an_update_with_no_clock_running(repos):
    home, his, first = repos
    runs, now = [], [0.]

    def run(command, environ):
        runs.append((command, environ))
        now[0] += 3600
        if len(runs) == 1:
            commit(home, 'two')
            return su.RESTART
        return 1
    code = su.keep_running(['run', '--only', 'continuous'], root=his, log=lambda _: None,
                           run=run, clock=lambda: now[0], addon=lambda *_: False)
    assert code == 1 and len(runs) == 2
    assert runs[0][0][-2:] == ['--only', 'continuous'] and not runs[0][1][su.AGAIN]
    assert runs[1][0][-5:] == ['--only', 'continuous', '--countdown', '2', '--no-town-start']
    assert runs[1][1][su.AGAIN] and runs[1][1][su.STARTED] == shell(home, 'rev-parse', 'HEAD')


def test_never_in_a_fight_and_not_without_the_keeper():
    now = [0.]

    def watch(**environ):
        return su.Watch(environ=environ, clock=lambda: now[0], newer=lambda *_: True)

    def state(**changes):
        return lambda: NS(truncated=False, player=NS(**{'dead': False, 'in_combat': False, **changes}))
    kept, alone = watch(**{su.STARTED: 'abc'}), watch()
    assert not kept.due(state())            # looked at the start
    now[0] = 61.
    assert not kept.due(state(in_combat=True)) and not kept.due(state(dead=True))
    ghost = lambda: NS(**vars(state(dead=True)()), death_state=NS(ghost=True))
    asked = kept.newer
    kept.newer = lambda *a: 'asked'
    assert kept.due(ghost) == 'asked'       # one that cannot get up may need the newer version
    kept.newer, kept.looked = asked, -1e9
    assert kept.due(state()) and not alone.due(state())


def test_a_changed_addon_is_copied_and_reloaded(tmp_path):
    ours, game = tmp_path/'addons'/'WotLKBuddyTelemetry', tmp_path/'game'
    ours.mkdir(parents=True)
    game.mkdir()
    (game/'Wow.exe').write_text('')
    for kind in ('lua', 'toc'):
        (ours/f'WotLKBuddyTelemetry.{kind}').write_text('new')
    def window():
        return (1, str(game)+'/Wow.exe')
    assert su.update_addon(tmp_path, lambda _: None, wow=window)
    assert not su.update_addon(tmp_path, lambda _: None, wow=window)
    assert not su.update_addon(tmp_path, lambda _: None, wow=lambda: None)


def test_wow_is_put_in_front_at_his_start_only():
    fronts, typed = [], []
    def ready(**environ):
        su.ready_wow(lambda _: None, countdown=5, environ=environ, sleep=lambda _: None, keyboard=object(),
                     front=lambda *_: fronts.append(1) or True, look=lambda: 'seen', driver=NS(chat=typed.append))
    ready(**{su.STARTED: 'abc', su.AGAIN: '', su.RELOAD: ''})
    assert fronts == [1] and not typed
    ready(**{su.STARTED: 'abc', su.AGAIN: '1', su.RELOAD: '1'})
    assert fronts == [1] and typed == ['/reload']
    ready()
    assert fronts == [1]


@pytest.mark.skipif(su.os.name != 'nt', reason='asks Windows for its windows')
def test_the_search_for_the_game_window_runs_on_windows():
    from wotlkbuddy.live.control import WindowsKeyboard
    assert su.wow_window() is None
    assert not su.wow_to_front(WindowsKeyboard(), lambda _: None)


def test_a_run_that_ends_for_a_newer_version_says_so_with_its_exit_code(monkeypatch):
    from wotlkbuddy.questing import session_controller as sc

    class Session:
        reason = 'newer_version'

        def __init__(self, *_):
            pass

        def begin(self):
            pass

        def run(self):
            return {}
    monkeypatch.setattr(sc, 'QuestSession', Session)
    monkeypatch.setattr(sc.self_update, 'ready_wow', lambda *_, **__: None)
    args = NS(enable_input=True, countdown=2, max_cycles=80, auto_minutes=180, monitor=0)
    with pytest.raises(SystemExit) as end:
        sc.run_continuous(args, progress=None, recover=None)
    assert end.value.code == su.RESTART


def kept_run(codes, seconds=600.):
    runs, now, waited, codes = [], [0.], [], iter(codes)

    def run(command, _):
        runs.append(command)
        now[0] += seconds
        return next(codes)
    code = su.keep_running(['run'], root=None, log=lambda _: None, run=run, git=lambda *_, **__: 'main',
                           clock=lambda: now[0], addon=lambda *_: False, wait=lambda *_: waited.append(1))
    return code, len(runs), len(waited)


def test_a_fault_of_the_bot_does_not_end_the_day():
    """Live 20261227-211933: 'Vec3' object has no attribute 'entry', and he stood in the Barrens."""
    assert kept_run([su.FAULT, su.FAULT, su.FAULT, 1]) == (1, 4, 0)
    assert kept_run([su.FAULT, su.FAULT, 1], seconds=20.) == (1, 3, 1)      # at once again: wait for a fix
    assert kept_run([1]) == (1, 1, 0)                                      # Escape or another window


def test_only_a_fault_in_the_code_counts_as_one(monkeypatch):
    from wotlkbuddy import cli
    monkeypatch.setattr(su, 'let_go_of_keys', lambda: None)

    def runs_into(exc):
        def func(_):
            raise exc
        return cli.execute_cli_command(NS(func=func))
    monkeypatch.setenv(su.STARTED, 'abc')
    assert runs_into(AttributeError('entry')) == su.FAULT and runs_into(RuntimeError('Escape pressed')) == 1
    assert runs_into(su.BotFault('a ValueError in mid-run')) == su.FAULT
    assert runs_into(RuntimeError('No verified session character')) == su.REFUSED
    assert runs_into(RuntimeError('WoW lost foreground; continuous session stopped')) == 1
    monkeypatch.delenv(su.STARTED)
    with pytest.raises(AttributeError):
        runs_into(AttributeError('entry'))


def test_a_version_that_stops_at_once_gives_way_to_the_one_before(repos):
    """Live 20261230-064336: the new version stopped twice in 24 seconds, and he stood still for seven hours."""
    home, his, first = repos
    ran, now, waited = [], [0.], []

    def run(command, environ):
        ran.append(((his/'bot.py').read_text(), environ[su.STARTED]))
        now[0] += 20 if ran[-1][0] == 'two' else 3600
        if len(ran) == 1:
            commit(home, 'two')
            return su.RESTART
        if ran[-1][0] == 'two':
            return su.FAULT
        if ran[-1][0] == 'one' and len(ran) == 4:
            return su.FAULT                                     # a rare one of the old version: on with it
        if ran[-1][0] == 'one':
            commit(home, 'three')
            return su.RESTART
        return 1
    code = su.keep_running(['run'], root=his, log=lambda _: None, run=run, clock=lambda: now[0],
                           addon=lambda *_: False, wait=lambda *_: waited.append(1))
    assert code == 1 and [text for text, _ in ran] == ['one', 'two', 'two', 'one', 'one', 'three'] and not waited
    assert ran[3][1] == ran[2][1] != first                      # it looks for one newer than the faulty one
    assert shell(his, 'rev-parse', '--abbrev-ref', 'HEAD') == 'main'


def test_a_version_that_gives_up_at_once_gives_way_too_even_at_his_own_start(repos):
    """Live 20261230-164942 and 165042: 'No session character' after 2 seconds, twice, and he stood there."""
    home, his, _ = repos
    now = [0.]

    def start(*endings):
        ran, endings = [], iter(endings)

        def run(*_):
            ran.append((his/'bot.py').read_text())
            code, seconds = next(endings)
            now[0] += seconds
            return code
        code = su.keep_running(['run'], root=his, log=lambda _: None, run=run, clock=lambda: now[0], addon=lambda *_: False)
        return code, ran
    assert start((1, 3600)) == (1, ['one'])                     # he stopped a version that ran well
    commit(home, 'two')
    assert start((su.REFUSED, 2), (1, 3600)) == (1, ['two', 'one'])
    assert start((1, 2)) == (1, ['two'])                        # Escape ends it, however early
    assert start((su.REFUSED, 2), (su.REFUSED, 2)) == (su.REFUSED, ['two', 'one'])      # not the version, then
    commit(home, 'three')
    assert start((1, 3600)) == (1, ['three']) and start((su.REFUSED, 2)) == (su.REFUSED, ['three'])
