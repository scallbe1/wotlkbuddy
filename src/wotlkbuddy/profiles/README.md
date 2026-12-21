# WotLKBuddy native quest profiles

The installed package owns this profile library. `Auto-Loader.xml` here says which bundled profile suits which characters (today: the Tirisfal profile for Undead Mages at levels 1–12). The runtime consults it first, then falls back to the user's existing Auto-Loader.xml for unmigrated levels, races and classes. To add a bundled profile for another race or faction, put the XML under `Horde/` or `Alliance/` and add a matching entry to `Auto-Loader.xml`; no code change is needed. Existing explicit --profile arguments continue to override selection where supported. The external profile root remains useful for unmigrated zones and additional vendor discovery. Do not overwrite imported source files.

## Tirisfal provenance and status

Seeded from the user-provided CopilotBuddy XML (Starter Guides (1-12) / Tirisfal Glades (1-12) [Undead Starter], supplied 2026-11-26). Renamed the internal profile, removed the unrelated Grawn Thromwyn vendor, and replaced the quest 375 conditional turn-in/abandon workaround with an ordinary turn-in. Quest 375 still needs explicit Coarse Thread purchasing and objective support before it can be completed automatically.

This is a curated starting copy, not a fully validated AzerothCore quest database. Quest IDs, hotspots, prerequisites, rewards and vendor inventories still require validation against the live server. Existing unsupported behavior and level-grind steps are not implemented merely by copying XML. Level-based selection does not guarantee all quests are completed before advancing to the next zone.

Native profiles are package data so editable installs and built wheels use the same version-controlled XML. Add regression tests under the repository tests/ directory for each migration.

## Mage class quests (Horde/Class/Mage-Class-Quests.xml)

Copied from the external Questing-profiles tree (`Profile v3/Horde/Class Quests_Mage Class Quests.xml`, Likon69/Questing-profiles at cbd53af) so the version that runs is the one in this repository. Bundled profiles are read before the external tree, so for quests from this file (the cross-profile journal restores them) this copy wins.

Changes from the source:

- Gathering Materials (1961): the Dalaran Mana Gems are farmed at the lower-level Dalaran camps north-west of the Sepulcher (Apprentices 13-14, Protectors 14-15, Mages 15-16), not at the southern camp of level 18-20 Watchers and Wizards behind the Vile Fin lake. Watchers, Wizards and Warders are no longer gem sources. Live 20261221-043443: three deaths to one level 20 Wizard and four to Vile Fin Oracles on the way there, at level 18.
