"""Live 20261219-183405: the addon sent 'ARM19' and the decoder refused the whole frame."""
import re
from pathlib import Path

from wotlkbuddy.live.codec import _STAT_PREFIXES, _stat_str_ok


def test_every_stat_token_the_addon_sends_is_accepted():
    lua = Path('addons/WotLKBuddyTelemetry/WotLKBuddyTelemetry.lua').read_text(encoding='utf-8')
    sent = set(re.findall(r"pushStat\('([A-Z]{3})'", lua))
    assert 'ARM' in sent and sent <= _STAT_PREFIXES
    assert _stat_str_ok('INT5,ARM19') and _stat_str_ok('ARM32')
    assert not _stat_str_ok('XYZ3')
