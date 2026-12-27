"""Everything the run prints goes into the run log."""
import sys

from wotlkbuddy.live import console_log


def test_prints_and_tracebacks_are_mirrored(tmp_path):
    path = console_log.start_run_log(tmp_path, version='t', stamp='x', force=True)
    try:
        try:
            with console_log.mirror_output():
                print('session summary line')
                raise RuntimeError('boom')
        except RuntimeError:
            pass
    finally:
        console_log.stop_run_log()
    text = open(path, encoding='utf-8').read()
    assert 'Session summary line' in text and 'RuntimeError: boom' in text and 'Traceback' not in text
    details = (tmp_path/'details'/'run-x.log').read_text('utf-8')
    assert 'session summary line' in details and 'Unhandled error' in details and 'Traceback' in details
    assert sys.stdout is sys.__stdout__ or not isinstance(sys.stdout, console_log._MirroredStream)
