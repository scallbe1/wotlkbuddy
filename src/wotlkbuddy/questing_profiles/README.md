# Questing profiles (imported)

A copy of [Likon69/Questing-profiles](https://github.com/Likon69/Questing-profiles) at commit cbd53af
(232 XML files: `Auto-Loader.xml`, `Profile v3/Horde`, `Profile v3/Alliance`, `Profile v3/Transport`,
`GoTo`, `Kick 58-80`), brought into this repository so every profile the bot runs is version-controlled
here. It is the default `--profiles-root`; `run` no longer needs that argument. The bundled native
profiles in `../profiles` (the Tirisfal starter) are still read first.

Edit these files here; the original tree is not consulted unless `--profiles-root` names it.

## Changes from the upstream copy

- `Profile v3/Horde/Class Quests_Mage Class Quests.xml`, Gathering Materials (1961): the Dalaran Mana
  Gems are farmed at the lower-level Dalaran camps north-west of the Sepulcher (Apprentices 13-14,
  Protectors 14-15, Mages 15-16), not at the southern camp of level 18-20 Watchers and Wizards behind
  the Vile Fin lake; Watchers, Wizards and Warders are no longer gem sources. Live 20261221-043443:
  three deaths to one level 20 Wizard there and four to Vile Fin Oracles on the way, at level 18.
- `Profile v3/Horde/Extra Zones_Silverpine Forest.xml`, The Hidden Niche (461): the hand-in at the Dusty
  Shelf (game object 112888, 971.9 704.9 85.0; map 65.4, 24.8) was left out as "not in 3.3.5a"; the realm
  has it (gameobject_questender), and the operator stood there and clicked it. Without it the quest sat in the
  journal as "missing_turnin".
