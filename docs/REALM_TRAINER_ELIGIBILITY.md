# Trainer eligibility

Run tools/export_mage_trainer_spells.sql against the read-only AzerothCore world
database; save the headered result as MageTrainerSpells.local.tsv alongside
CreatureSpawns.db. The export covers default Mage class trainer associations;
custom gossip-specific trainer overrides may need a separate export. Static
level eligibility does not prove a spell is learnable: live service checks
remain authoritative. Without the TSV, routine automatic training still has
a 300-yard measured walking-route budget. A blocked completed-quest delivery
takes precedence over optional training. An entirely empty trainer audit is
not a completed class training check.
