"""The addon only places spells it lists as managed; it must list every spell
the bot manages, or placement silently fails (live 20261214-045837:
'Placement of Arcane Explosion not verified on visible button 6')."""
import re
from pathlib import Path

from wotlkbuddy.combat.mage_profile import MAGE as MAGE_PROFILE

ADDON = Path(__file__).resolve().parents[1] / 'addons' / 'WotLKBuddyTelemetry' / 'WotLKBuddyTelemetry.lua'


def test_the_addon_manages_every_spell_the_bot_puts_on_the_bar():
    text = ADDON.read_text(encoding='utf-8')
    block = re.search(r'local managedMageSpells = \{(.*?)\}', text, re.S).group(1)
    listed = set(re.findall(r"\['([^']+)'\]=true", block)) | set(re.findall(r"(\w+)=true", block))
    assert set(MAGE_PROFILE.managed_actions) <= listed
