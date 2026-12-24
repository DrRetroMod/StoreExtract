# Coverage

The store games StoreExtract knows how to get ROMs out of. Each has a module (a checklist of expected ROMs and, where needed, a decoder) in `romextractor/collections/`. Games without a module are still scanned by header, when you use `extract --unmatched` or add their folder yourself.

| Status | Meaning |
|---|---|
| **Tested** | Has a module and was checked against a real copy. Results listed. |
| Module | Has a module with a checklist and hashes, but no real copy has been scanned yet. |
| Not ROMs | A native remaster or reimplementation; there is no original ROM inside. |

Anything found but not verifiable is kept in `_Unverified/`, since it may be a version No-Intro hasn't catalogued.

## Supported store games

| Game | Store | Status | Results |
|---|---|---|---|
| A Boy and His Blob: Retro Collection | Steam / Switch | Module |  |
| Atari Vault | Steam | Module |  |
| Blizzard Arcade Collection | Battle.net | Module |  |
| Bubsy Two-Fur | Steam | Module |  |
| Bubsy: The Purrfect Collection | Steam | Module |  |
| Capcom Town | Steam / web | Module |  |
| Castlevania Advance Collection | Steam | Module |  |
| Castlevania Anniversary Collection | Steam | Module |  |
| COLLECTION of SaGa FINAL FANTASY LEGEND | Steam / Switch | Module |  |
| ColecoVision Flashback | Steam | **Tested** | Installer: 40/40 + BIOS |
| Contra Anniversary Collection | Steam / GOG | Module |  |
| Disney Classic Games Collection (incl. Jungle Book DLC) | Nintendo Switch (also Steam/GOG) | **Tested** | Nintendo Switch: 10/11 |
| DOOM 64 | Epic Games (Nightdive remaster) | Not ROMs | Native remaster: no ROM inside. |
| Gimmick! Special Edition | Steam | Module |  |
| Intellivision Collection of Classic Games | PC | Module |  |
| Jaws Retro Collection | Steam / Switch | Module |  |
| Jurassic Park Classic Games Collection | Steam / Switch | Module |  |
| MARVEL MaXimum Collection | Steam / Switch | Module |  |
| Mega Man Battle Network Legacy Collection Vol. 1 | Steam | Module |  |
| Mega Man Battle Network Legacy Collection Vol. 2 | Steam | Module |  |
| Mega Man Legacy Collection | Steam | Module |  |
| Mega Man X Legacy Collection | Steam | Module |  |
| Namco Museum Archives Vol. 1 & 2 | Steam | Module |  |
| NEOGEO POCKET COLOR SELECTION Vol. 1 | Steam | **Tested** | Steam: 12/12 + 2 BIOS |
| NEOGEO POCKET COLOR SELECTION Vol. 2 | Steam | **Tested** | Steam: 15/15 + 2 BIOS |
| Nickelodeon Splat Pack | Steam / Switch | Module |  |
| Rayman 30th Anniversary Edition | Steam / consoles | Module |  |
| Rugrats: Retro Rewind Collection | Steam / Switch | Module |  |
| SEGA Mega Drive & Genesis Classics (Steam) | Steam | Module |  |
| SNK 40th Anniversary Collection | PC (Steam / Amazon Prime Gaming) | **Tested** | PC (Steam / Amazon Prime Gaming): 18/18 |
| SNK VS. CAPCOM: THE MATCH OF THE MILLENNIUM | Steam | **Tested** | Steam: 1/1 |
| Super Bomberman Collection | Steam / Switch | Module |  |
| Teenage Mutant Ninja Turtles: The Cowabunga Collection | Steam | Module |  |
| The Disney Afternoon Collection | Steam | Module |  |
| The Ren & Stimpy Show: Classic Collection | Steam | Module |  |
| Videopac Collection 1 | Steam | Module |  |
| Wonder Boy: The Dragon's Trap | Epic Games / Steam | Module |  |
| Zombies Ate My Neighbors and Ghoul Patrol | Steam / GOG | Module |  |

## Generic

Most of these ship the ROM as a plain file, so the scanner should find them with no module (untried): Super 3D Noah's Ark, Jim Power, Legend, Iron Commando, Dorke and Ymp, River City Girls Zero, Demons of Asteborg, Astebros, Snow Bros, Earnest Evans, Clock Tower Rewind, Rendering Ranger R2, Return of Double Dragon, Double Dragon Advance, Glover, Justice Ninja Casey, Feudal Bros, Psycho Dream, Griffin, Scurge: Hive, Dino Land, Final Zone, Traysia, Marron's Day, Sunsoft Is Back!, Route-16 Turbo, Abarenbou Tengu & Zombie Nation, Gargoyles Remastered, Top Racer.

## Out of scope

Arcade and Neo Geo releases and collections, mini consoles, Switch Online and other service catalogues, and games that are ports rather than ROMs. Disc images and cartridge dumps (GameCube, Wii, PS2, Xbox 360, N64, DS and the like) belong to RomExtract.

## BIOS and boot ROMs

Atari Vault's 5200 BIOS, Videopac Collection 1's G7400 BIOS and NGPC Selection's NGP/NGPC BIOS are saved under `BIOS/`.
