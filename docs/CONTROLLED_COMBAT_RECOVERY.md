# Controlled combat recovery

When the priority attacker is defeated, the last exact Polymorph escort
remains protected at critical HP. The defense loop observes instead of
repeatedly acquiring targets while the exact controlled target remains verified and health is stable.
Use one verified bandage on the player only if Recently Bandaged is
explicitly absent, the slot is stable, and enough control time remains.
Nearby potential hostiles no longer veto First Aid. Observe two half-second
samples without health loss before use; damage interrupts the recovery.
Log the reason for blocked recovery instead of silently reacquiring targets.
Monitor fresh health, aura and nearby threats throughout the channel.
Food and water remain out-of-combat actions. If recovery is interrupted,
return to live defensive assessment; no automatic unverified retreat.

Reinstall the updated telemetry addon and /reload: the optional BF record
reports Recently Bandaged. Older addons cannot authorize an in-combat
bandage. A bandage attempt is bounded to once per linked encounter.
