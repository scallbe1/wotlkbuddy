"""WotLK Mage leveling and combat doctrine; no quest IDs or locations."""
from wotlkbuddy.combat.profile_types import CharacterProfile, Rotation, RotationRule, ControlRule, BuffRule

POLYMORPH_RULE = ControlRule('Polymorph', 'Polymorph',
                            frozenset({'Humanoid', 'Beast', 'Critter'}), 20.,
                            'control the healer or highest-risk caster','verified_polymorph_id')

MAGE = CharacterProfile(
    class_token='MAGE',
    rotation=Rotation('MAGE', (
        # Maintenance buffs remain a separate pre-combat behavior.
        # The operator's doctrine (run 20261129-172314: unconditional Frostbolt
        # outranked Fireball 10-to-20, so Fireball never fired): Frostbolt
        # opens the pull to slow the melee attacker, Fireball is the filler
        # while the target is healthy, Fire Blast executes a nearly-dead
        # target.  Frostbolt re-applies only after the slow drops, ranked
        # below Fireball so the filler wins otherwise.
        RotationRule('Fire Blast', 5, max_target_health_fraction=.25),
        RotationRule('Frostbolt', 10, required_target_debuff_absent='Frostbolt'),
        RotationRule('Fireball', 15),
        # Frostbolt before Fire Blast: a Fire Blast that does not kill only
        # spends the cooldown the finisher needs. It stays as the last resort
        # for when neither cast is usable (silence, mana).
        RotationRule('Frostbolt', 20),
        RotationRule('Fire Blast', 25),
    )),
    opening=Rotation('MAGE',(RotationRule('Frostbolt',1),
                             RotationRule('Fireball',2),RotationRule('Fire Blast',3))),
    starter_attack='Fireball',
    talents=(
        ('Improved Frostbolt',5),
        ('Ice Shards',3),
        ('Precision',2),
        ('Icy Veins',1),
        ('Precision',3),
        ('Frostbite',3),
        ('Frost Channeling',3),
        ('Arctic Reach',2),
        ('Cold Snap',1),
        ('Shatter',3),
        ('Permafrost',3),
        ('Piercing Ice',3),
        ('Ice Barrier',1),
        ('Arctic Winds',4),
        ('Fingers of Frost',2),
        ('Empowered Frostbolt',2),
        ('Arctic Winds',5),
        ('Summon Water Elemental',1),
        ('Enduring Winter',3),
        ('Brain Freeze',3),
        ('Chilled to the Bone',3),
        ('Deep Freeze',1),
        ('Chilled to the Bone',5),
        ('Shattered Barrier',2),
        ('Cold as Ice',2),
        ('Ice Floes',3),
        ('Frost Warding',1),
        ('Arcane Subtlety',2),
        ('Arcane Focus',3),
        ('Arcane Concentration',5),
    ),
    controls=(POLYMORPH_RULE,),
    buffs=(
        BuffRule('Frost Armor','knows_frost_armor','armor_active',('/cast Frost Armor',),required=True),
        BuffRule('Arcane Intellect','knows_intellect','intellect_active',
            ('/cast [target=player] Arcane Intellect','/cast Arcane Intellect'),clear_target=True),
    ),
    managed_actions=('Fireball','Frostbolt','Frost Nova','Polymorph','Fire Blast',
                     'Arcane Intellect','Frost Armor','Blink','Icy Veins','Blizzard'),
    minimum_levels=(('Fireball',1),('Frost Armor',1),('Frostbolt',4),
                    ('Fire Blast',6),('Polymorph',8),('Arcane Intellect',8),('Frost Nova',10),
                    ('Blink',20),('Icy Veins',20),('Blizzard',20)),
    essential_levels=(('Frostbolt',4),('Frost Nova',10),('Fire Blast',6),('Polymorph',8)),
)
