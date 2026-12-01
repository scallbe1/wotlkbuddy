"""Existing partial Priest policy, not a supported live questing class."""
from wotlkbuddy.combat.profile_types import CharacterProfile, Rotation, RotationRule

ROTATION = Rotation('PRIEST', (
        # Friendly-target heals and shields require an explicit self-target
        # executor; an enemy-targeting damage executor MUST NOT cast them.
        RotationRule('Shadow Word: Pain', 10,
                     required_target_debuff_absent='Shadow Word: Pain'),
        RotationRule('Mind Blast', 20),
        RotationRule('Smite', 30),
    ))
PRIEST = CharacterProfile('PRIEST',ROTATION,ROTATION,'Smite',(
        ('Spirit Tap',5),
        ('Improved Spirit Tap',2),
        ('Darkness',5),
        ('Shadow Focus',3),
    ))
