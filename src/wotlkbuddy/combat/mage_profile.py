"""WotLK Mage leveling and combat doctrine; no quest IDs or locations."""
from wotlkbuddy.combat.profile_types import CharacterProfile, Rotation, RotationRule, ControlRule, BuffRule

POLYMORPH_RULE = ControlRule('Polymorph', 'Polymorph',
                            frozenset({'Humanoid', 'Beast', 'Critter'}), 20.,
                            'control the healer or highest-risk caster','verified_polymorph_id')

MAGE = CharacterProfile(
    class_token='MAGE',
    rotation=Rotation('MAGE', (
        # Maintenance buffs remain a separate pre-combat behavior.
        # The operator's demo 20261221-125252 (level 19, 23 fights): Fireball opens
        # at 30-35 yards and keeps going even with the mob at his side; a
        # Rot Hide dies in 3-4 casts (~9 s, 20-75 damage taken). Frostbolt
        # only finishes a nearly dead one (runtime NEARLY_DEAD), and Fire
        # Blast executes. The Frostbolt chain (demo 20261219-222115, level
        # 16) took 6-7 casts and 100-150 health a fight at level 19.
        # The operator: that is a level 18-19 tactic. runtime.harder_bolt_first puts
        # Frostbolt ahead whenever his ranks make it the harder hitter per
        # second (level 20 with Frostbolt rank 4, 26 with rank 5, ...).
        RotationRule('Fire Blast', 5, max_target_health_fraction=.25),
        RotationRule('Fireball', 10),
        # Frostbolt before Fire Blast: a Fire Blast that does not kill only
        # spends the cooldown the finisher needs. It stays as the last resort
        # for when neither cast is usable (silence, mana).
        RotationRule('Frostbolt', 20),
        RotationRule('Fire Blast', 25),
    )),
    opening=Rotation('MAGE',(RotationRule('Fireball',1),
                             RotationRule('Frostbolt',2),RotationRule('Fire Blast',3))),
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
                     'Arcane Intellect','Frost Armor','Blink','Icy Veins','Counterspell','Blizzard'),
    minimum_levels=(('Fireball',1),('Frost Armor',1),('Frostbolt',4),
                    ('Fire Blast',6),('Polymorph',8),('Arcane Intellect',8),('Frost Nova',10),
                    ('Blink',20),('Icy Veins',20),('Blizzard',20),('Counterspell',24)),
    essential_levels=(('Frostbolt',4),('Frost Nova',10),('Fire Blast',6),('Polymorph',8)),
)
