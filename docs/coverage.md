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

## Source port game data

Besides ROMs, StoreExtract finds the original game files that source ports need and copies them out (`python3 -m storeextract ports extract`, or the **Source port game data** card). Files are matched by size and hash against official releases, so the Steam, GOG, Unity and KEX re-release builds are told apart. Per-release status is in the [compatibility tracker](https://github.com/DrRetroMod/StoreExtract-Compatibility).

| Family | Titles | Known releases | Ports that use them |
|---|---:|---:|---|
| Doom | 9 | 35 | GZDoom, UZDoom, DSDA-Doom, Woof!, Crispy Doom, Chocolate Doom, Nugget Doom, Eternity Engine |
| Doom 64 | 1 | 2 | Doom64EX+, GZDoom |
| Heretic / Hexen | 6 | 12 | GZDoom, UZDoom, DSDA-Doom, Woof!, Crispy Doom, Chocolate Doom, Nugget Doom, Eternity Engine |
| Strife | 2 | 5 | GZDoom, UZDoom, Chocolate Strife, Rogue Engine |
| Quake | 5 | 10 | QuakeSpasm, vkQuake, Ironwail, QuakeSpasm-Spiked |
| Quake II | 1 | 1 | Yamagi Quake II, Q2PRO, Q2REPRO |
| Quake III Arena | 1 | 1 | ioquake3 |
| Wolfenstein 3D / Spear of Destiny | 4 | 5 | ECWolf, Wolf4SDL |
| Duke Nukem 3D | 7 | 11 | EDuke32, Raze |
| Blood | 4 | 4 | NBlood, Raze, EDuke32 |
| Shadow Warrior | 3 | 6 | Raze, VoidSW (EDuke32) |
| Redneck Rampage | 2 | 2 | Raze, Rednukem |
| NAM / WWII GI | 4 | 4 | Raze, EDuke32, Rednukem |
| Powerslave / Exhumed | 2 | 2 | Raze, PCExhumed |
| Descent | 2 | 6 | DXX-Rebirth (D1X), DXX-Rebirth (D2X) |
| Rise of the Triad | 2 | 3 | Taradino, rottexpr |
| Tomb Raider | 3 | 3 | OpenLara |
| Undertale | 1 | 1 | Butterscotch, UndertaleNDS |
| Half-Life / Team Fortress Classic | 4 | 4 | Xash3D-FWGS |
| The Elder Scrolls (Morrowind, Arena, Daggerfall) | 3 | 3 | OpenMW, OpenTESArena, Daggerfall Unity |
| Fallout (1, 2) | 2 | 2 | Fallout CE, Fallout 2 CE |
| Jedi Knight (Dark Forces II, Mysteries of the Sith) | 2 | 2 | OpenJKDF2 |
| Doom 3 (and BFG Edition) | 2 | 2 | dhewm3, RBDoom3BFG |

Hashes come from the [libretro database](https://github.com/libretro/libretro-database) DATs, [Raze's `grpinfo.txt`](https://github.com/ZDoom/Raze) and Debian's [game-data-packager](https://salsa.debian.org/games-team/game-data-packager) (Descent, Descent II and Rise of the Triad); `python3 tools/make_ports.py` rebuilds the table. Demos, betas, alphas, console ports and fan games are left out. An IWAD, GRP or HOG the table doesn't know (a newer re-release, say) is kept under `_Unverified`.

Installers: a GOG `setup_*.exe` (Inno Setup) is searched through its own file list, by MD5 or SHA-1, without unpacking it, and only the matching files are extracted. That needs `innoextract` on the PATH. Tomb Raider I-III Remastered (the level, sound and music files OpenLara reads) and Undertale (`data.win`, for Butterscotch and UndertaleNDS) are recorded from GOG installers' own file lists, since no public database lists them, and say so in the table. Wolfenstein 3D and Spear of Destiny are found inside installers by their GAMEMAPS file, whose MD5 was recorded from a copy with the known CRC; the other files of the game come with it. Releases the table knows only by CRC (the Build engine games) are found in installed folders but not inside installers.

Half-Life, Opposing Force and Blue Shift (for Xash3D-FWGS) have no per-file hash list anywhere public: Steam ships them as thousands of loose files. They are recognised by their folder (`valve`, `gearbox`, `bshift` holding a `liblist.gam`, and `halflife.wad` for the base game), copied whole minus programs (`.dll`, `.exe`, configs), and marked as not hash-checked.

ScummVM and DOSBox games are not in a table: any game that ships with either emulator (installed or inside a GOG installer) is found and copied without the emulator. ScummVM's own detection confirms its games when ScummVM is installed.

## Generic

Most of these ship the ROM as a plain file, so the scanner should find them with no module (untried): Super 3D Noah's Ark, Jim Power, Legend, Iron Commando, Dorke and Ymp, River City Girls Zero, Demons of Asteborg, Astebros, Snow Bros, Earnest Evans, Clock Tower Rewind, Rendering Ranger R2, Return of Double Dragon, Double Dragon Advance, Glover, Justice Ninja Casey, Feudal Bros, Psycho Dream, Griffin, Scurge: Hive, Dino Land, Final Zone, Traysia, Marron's Day, Sunsoft Is Back!, Route-16 Turbo, Abarenbou Tengu & Zombie Nation, Gargoyles Remastered, Top Racer.

## Out of scope

Arcade and Neo Geo releases and collections, mini consoles, Switch Online and other service catalogues, and games that are ports rather than ROMs. Disc images and cartridge dumps (GameCube, Wii, PS2, Xbox 360, N64, DS and the like) belong to RomExtract.

## BIOS and boot ROMs

Atari Vault's 5200 BIOS, Videopac Collection 1's G7400 BIOS and NGPC Selection's NGP/NGPC BIOS are saved under `BIOS/`.
