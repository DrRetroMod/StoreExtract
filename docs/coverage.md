# Coverage

What RomExtract does for each game on the preservation master list. Test results for each region and revision are in the [RomExtract Compatibility Tracker](https://github.com/DrRetroMod/RomExtract-Compatibility). Statuses:

| Status | Meaning |
|---|---|
| **Tested** | Has a module and was checked against a real copy. Results listed. |
| **Module** | Has a module with a checklist and hashes from RED-Project or game-extraction-toolbox, but no real copy has been scanned yet. |
| **Generic** | No module. The scanner still finds ROMs if they are stored whole, or inside a container it can open (zip, 7z, Yaz0/Yay0, RARC, U8, CPK, AFS, NitroFS, UnityFS, M2 archives and more), and names them by No-Intro hash. Untried. |
| **Needs work** | The ROMs are stored in a converted or custom-compressed form that nobody has documented yet. |
| **Not ROMs** | The games are rewritten ports or reimplementations; there is no original ROM inside. |
| **Out of scope** | Arcade/MAME sets, mini consoles, console firmware and Virtual Console/online-service catalogues. These would be a separate project. |

Anything RomExtract finds but cannot verify is still kept, in `_Unverified/`, since it may be a version No-Intro hasn't catalogued.

## 1. Nintendo GameCube

| Game | Status | Notes |
|---|---|---|
| Animal Crossing | **Tested** (Europe, USA) | 34 NES games and the FDS BIOS. Australia is in the module, untested. |
| Doubutsu no Mori+ / e+ (Japan) | **Module** | Japanese versions are in the Animal Crossing module, untested. |
| Zelda: Collector's Edition | **Tested** (Europe) | Zelda I & II, Ocarina of Time, Majora's Mask. USA and Japan untested. |
| Zelda: Ocarina of Time / Master Quest | **Tested** (Europe) | USA and Japan (Toki no Ocarina GC) are in the module, untested. |
| Sonic Mega Collection | **Tested** (Europe) | |
| Sonic Gems Collection | **Tested** (Europe) | |
| Sonic Adventure DX: Director's Cut | **Tested** (Europe Rev 1) | All 12 Game Gear games. |
| Pokémon Box: Ruby & Sapphire | **Tested** (Europe Rev 1) | 20 Ruby/Sapphire ROMs and the GBA BIOS. The BIOS has two instructions patched on disc; RomExtract restores the original bytes, so it matches the real BIOS. |
| Pokémon Channel | **Tested** (Europe) | 12 Pokémon mini ROMs (3 in No-Intro, 9 kept as unverified) and the BIOS. Versions 0.0.7 to 0.0.10 miss the 9. |
| Fight Night Round 2 | Generic | Super Punch-Out!! is reported as stored whole. |
| Metroid Prime | **Tested** (Europe) | NES Metroid. |
| Star Fox: Assault | **Tested** (Europe) | Xevious, Battle City, Star Luster. |
| Nintendo Puzzle Collection (Japan) | Generic | GBA multiboot programs are picked up by header. |
| Naruto Collection, Tower of Druaga (JP), MGS: The Twin Snakes special disc | Generic | |
| Mega Man Anniversary Collection, Mega Man X Collection | Not ROMs | Re-built ports, per the list's own notes. |
| Midway Arcade Treasures 1–3, Namco Museum 50th | Out of scope | Arcade. |
| Intellivision Lives! | Generic | Intellivision ROMs have no header; turn on Deep scan. |
| Other GBA multiboot targets (Crash Blast!, Dakar 2, PSO NiGHTS, demo discs) | Generic | Multiboot programs are found by header and kept as unverified when No-Intro doesn't list them. |

## 2. Nintendo 64

| Game | Status | Notes |
|---|---|---|
| Doubutsu no Mori | Generic | Tested: 7 Famicom games verified, the rest kept as unverified. |
| Excitebike 64 | Needs work | NES Excitebike isn't stored whole or in any known N64 compression (checked: Yay0, Yaz0, MIO0, gzip, deflate). |
| Pokémon Stadium (JP), Stadium 2, Stadium Gold & Silver | **Tested** (Europe) | Game Boy and Game Boy Color boot ROMs. |
| Donkey Kong 64 | Not ROMs | Jetpac and Donkey Kong are N64 reimplementations. |
| GoldenEye 007 | Not ROMs | The leftover ZX Spectrum emulator has no game ROMs. |

## 3. Nintendo Wii

| Game | Status | Notes |
|---|---|---|
| Kirby's Dream Collection | **Tested** (USA), partial | 5 of 6 from the whole disc (needs the Wii common key). Kirby Super Star is verified with its sound put back; Kirby's Dream Land 3 can't be made exact. |
| Super Smash Bros. Brawl / Dairantou Smash Bros. X | **Tested** (Europe Rev 1) | All 13 Masterpieces, SNES sound put back. Needs the Wii common key. |
| Super Mario All-Stars 25th Anniversary | Generic | |
| Dragon Quest 25th Anniversary (JP) | Generic | |
| Metal Slug Anthology, SNK Arcade Classics, Data East, Namco Museum Megamix/Remix, Milestone Shooting | Out of scope | Arcade / Neo Geo. |
| Wii Virtual Console | Out of scope | |

## 4. Nintendo Wii U

| Game | Status | Notes |
|---|---|---|
| Super Smash Bros. for Wii U | **Tested** (Europe) | All 23 Masterpieces from the game's data packs, SNES sound put back. |
| NES Remix, NES Remix 2, NES Remix Pack, amiibo Tap, amiibo Touch & Play, Super Mario 3D World | Generic | Needs the decrypted game files (RomExtract reads Wii U installs, not encrypted discs). |
| Wii U Virtual Console | Out of scope | |

## 5. Game Boy Advance

| Game | Status | Notes |
|---|---|---|
| Classic NES Series | Needs work | The NES games are converted to a GBA-specific layout, not stored as NES ROMs. Checked on all 11 carts. |
| Famicom Mini series (incl. the Disk System titles) | Needs work | Same converted layout. The Famicom Mini FDS BIOS (CRC `6C1BCC70`) is recognised when found. |
| Hudson Best Collection 1–6, Kunio-kun Nekketsu Collection 1–2, Jajamaru Jr. Denshouki | Generic | Vaiski's romextract has extraction scripts for these (GPL-3.0, not used here). Not yet a module. |
| Metroid: Zero Mission | Needs work | The NES Metroid is in the cart but rearranged; RomExtract keeps it as an unverified 128 KB file. |
| Phantasy Star Collection, Sonic the Hedgehog Genesis | Not ROMs | Conversions. |
| Activision Anthology (GBA) | Generic | |

## 6. Nintendo DS

| Game | Status | Notes |
|---|---|---|
| Sonic Classic Collection | **Tested** (Europe) | All 7 ROMs. SEGA's DS changes are undone and the DS copies kept. |
| Contra 4 / Contra Dual Spirits | Generic | NES Contra and Super C; the cart's files are unpacked and searched. |
| Atari Greatest Hits 1–2, Intellivision Lives! (DS) | Generic | 2600 and Intellivision ROMs have no header; turn on Deep scan. |
| Namco Museum DS | Out of scope | Arcade. |
| Retro Game Challenge, Dragon Ball DS 2, Ganbare Goemon Toukai Douchuu | Generic | |

## 7. Nintendo 3DS

| Game | Status | Notes |
|---|---|---|
| Ultimate NES Remix, Mega Man Legacy Collection 3DS, Kunio-kun Famicom-Hen, J Legend Retsuden, Medarot Classics, Lost Heroes, PachiPara 3D, Sega 3D Classics / Fukkoku Archives | Generic | Needs decrypted game files. |
| 3DS Virtual Console | Out of scope | The 3DS VC FDS BIOS variants are recognised when found. |

## 8. PlayStation

| Game | Status | Notes |
|---|---|---|
| Chrono Trigger (JP), Final Fantasy Chronicles, Rockman Complete Works 1–6, Sonata, Memorial Series Sunsoft 1–6, Jaleco Collection, Tantei Jinguuji Saburou, Namco Anthology 1–2 | Generic | PlayStation disc images are read; nothing tried on a real disc yet. |
| Zanac X Zanac | Needs work | Reported as not extractable. |
| Namco Museum 1–5/Encore, Capcom Generations, Atari/Williams Arcade collections | Out of scope | Arcade. |

## 9. PlayStation 2

| Game | Status | Notes |
|---|---|---|
| Sega Genesis Collection | Module | Untested on a real disc. |
| Sonic Mega Collection Plus | **Tested** (Europe) | |
| Sonic Gems Collection (PS2) | Generic | |
| Activision Anthology | Module | Reads Activision's RPF packs. Untested on a real disc. |
| Intellivision Lives! | **Tested** (Europe) | All 75 games and 2 BIOS files. |
| Sega Ages 2500 (Hokuto no Ken, Gunstar Heroes Treasure Box, Fantasy Zone, Monster World, Phantasy Star, Tetris, others) | Generic | |
| Kinnikuman Muscle Grand Prix 2 Tokumori | Generic | |
| Atari Anthology, Capcom Classics, Midway Arcade Treasures, Taito Legends/Memories, Namco Museum 50th, Metal Slug, Oretachi Geasen Zoku, SNK collections | Out of scope | Arcade / Neo Geo. |
| Mega Man Anniversary, Mega Man X Collection | Not ROMs | |
| Metal Gear Solid 3: Subsistence | Not ROMs | MSX2 games are modified and reported as not extractable. |

## 10. PSP

| Game | Status | Notes |
|---|---|---|
| Sega Genesis / Mega Drive Collection | Module | Same as PS2. |
| TwinBee Portable, EA Replay, Activision Hits Remixed, Capcom Classics Reloaded (SNES parts), Atari Classics Evolved | Generic | |
| PC Engine Best Collection (Soldier, Tengai Makyou, Ginga Ojousama) | Generic | HuCard `.pce` files and the Super System Card are picked up by hash. CD games use re-encoded audio, so they can't match the original discs. |
| Salamander Portable, Gradius, Parodius, Capcom Puzzle World, Midway, Namco, SNK collections | Out of scope | Arcade. |
| PSP digital releases | Out of scope | |

## 11. PlayStation 3 and 13. Xbox 360

| Game | Status | Notes |
|---|---|---|
| Sega Mega Drive Ultimate Collection / Sonic's Ultimate Genesis Collection | **Tested** (Europe, Xbox 360) | All 42 ROMs. |
| Sonic Generations, Splatterhouse (2010), Ecco and Comix Zone (XBLA), Sega Vintage Collection | Generic | Needs the extracted game files. |
| Jetpac Refuelled | Generic | ZX Spectrum isn't a system RomExtract names yet; found files stay unverified. |
| Arcade collections, PS1/PS2/PC Engine Classics catalogues | Out of scope | |

## 12. Original Xbox

| Game | Status | Notes |
|---|---|---|
| Ninja Gaiden (2004) | Generic | |
| Sonic Mega Collection Plus | Generic | Same data as the tested PS2 version. |
| Intellivision Lives! | Generic | |
| Mega Man Anniversary | Not ROMs | |
| Ninja Gaiden Black, TMNT 3, arcade collections | Out of scope | Arcade. |

## 14. Sega Saturn, 15. Dreamcast, 16. Mega-CD

| Game | Status | Notes |
|---|---|---|
| Sega Ages Phantasy Star Collection, I Love Mickey/Donald, Thunder Force Gold Packs | Generic | |
| Sega Smash Pack Vol. 1 (DC), Dream Passport 3 | Generic | |
| Sonic Jam | Not ROMs | Tested: nothing found; the games are modified Saturn ports. |
| Shenmue I/II | Not ROMs | Tested: nothing found; the arcade games appear to be reimplementations. |
| Sega Classics Arcade Collection (Mega-CD) | Not ROMs | Tested: nothing inside. |
| Yu Suzuki Game Works, arcade collections, Bang Bang Busters | Out of scope | |

## 17. Other consoles

| Game | Status | Notes |
|---|---|---|
| Makai Toushi SaGa (WonderSwan Color) | Generic | |
| Neo Geo CD | Out of scope | |
| PS Vita, PS4/PS5/Xbox One/Series (Rare Replay, MediEvil, Cotton Saturn Tribute and others) | Generic | Only once the game files are decrypted. |

## 18. Nintendo Switch

| Game | Status | Notes |
|---|---|---|
| Disney Classic Games Collection (with Jungle Book) | **Tested** (Switch), partial | 10 of 11. |
| TMNT: The Cowabunga Collection | Module | |
| SNK 40th Anniversary | **Tested** (PC) | All 18 NES ports. |
| SNK vs. Capcom: Match of the Millennium, NGPC Selection 1–2 | **Tested** (Steam) | All 28 ROMs and the BIOS files. |
| Mega Man Legacy Collection 1, Mega Man X Legacy Collection 1 | Module | |
| Mega Man Battle Network Legacy Collection 1–2 | Module | |
| Castlevania Anniversary / Advance, Contra Anniversary | Module | M2 archives are unpacked with each collection's key. |
| Namco Museum Archives 1–2 | Module | No checklist yet. |
| Collection of SaGa | Module | Unity asset bundles are unpacked. |
| Super Bomberman Collection | Module | |
| Rayman 30th Anniversary | Module | Includes the emulator's own Game Boy boot ROMs (not Nintendo's). |
| Bubsy Purrfect, Jaws, Jurassic Park, MARVEL MaXimum, Rugrats, Nickelodeon Splat Pack, Boy and His Blob | Module | |
| Animal Crossing: New Horizons | Generic | The FDS BIOS variants are recognised by CRC if found. |
| Super Mario 3D All-Stars, NWC: NES Edition, Fire Emblem Shadow Dragon, Pokémon FireRed/LeafGreen | Generic | |
| Mega Man Legacy 2, X Legacy 2, Zero/ZX, Star Force, Castlevania Dominus | Not ROMs | Ports, per the list's own notes. |
| Capcom Arcade Stadium, fighting collections, Arcade Archives, ACA Neo Geo, Darius, Toaplan, S-Tributes and other arcade collections | Out of scope | |
| Atari 50, Tetris Forever, Llamasoft, Karateka, Blizzard Arcade, Disney Afternoon, Double Dragon & Kunio-kun, Medarot Classics Plus, Turrican, Worms, Snow Bros, Clock Tower, Last Ninja, Sega Ages, Wonder Boy collections, Sonic Origins, Pac-Man Museum+, Namcot Collection, Yu-Gi-Oh! Early Days, MGS Master Collection | Generic | MGS Master Collection uses the same M2 archive as Castlevania, so it is unpacked; its MSX and NES games may match, its PS1 discs probably won't match Redump. |
| Nintendo Classics / Switch Online | Out of scope | |

## 19. Older PC and Mac releases

| Game | Status | Notes |
|---|---|---|
| Activision's Atari 2600 Action Pack 1 | Module | Packs 2 and 3: Generic. |
| Activision Anthology Remix Edition | Module | |
| Atari: 80 Classic Games in One | **Tested** (Europe), partial | 70 of 71. |
| Sega Smash Pack 1 and 2 (PC) | Module | |
| Sonic Adventure DX (PC) | **Tested** | Same Game Gear set as the GameCube. |
| Konami Collector's Series: Castlevania & Contra | Generic | |
| Intellivision Lives! / Intellivision Rocks (PC) | Generic | The Executive and Graphics ROMs are recognised by your BIOS folder. |
| Ys Complete Works (JP), MediaKite, Sega Game Honpo, MSX Magazine editions | Generic | |
| Atari's Greatest Hits, Atari Game Vault | Generic | |
| Taito Legends, Bubble Bobble & Rainbow Islands, Midway, Irem | Out of scope | Arcade. |

## 20. Modern PC releases

| Game | Status | Notes |
|---|---|---|
| Sega Mega Drive & Genesis Classics | Module | |
| Wonder Boy: The Dragon's Trap | Module | |
| Bubsy Two-Fur | Module | |
| Atari Vault | Module | 2600 and 5200 games and the 5200 BIOS. |
| Capcom Town, Gimmick! Special Edition, Intellivision Collection, Ren & Stimpy, Videopac Collection 1 (with G7400 BIOS) | Module | |
| Zombies Ate My Neighbors & Ghoul Patrol | Module | Both SNES ROMs are inside the .exe. |
| Super 3D Noah's Ark, Jim Power, Legend, Iron Commando, Dorke and Ymp, River City Girls Zero, Demons of Asteborg, Astebros, Snow Bros, Earnest Evans, Clock Tower Rewind, Rendering Ranger R2, Return of Double Dragon, Double Dragon Advance, Glover, Justice Ninja Casey, Feudal Bros, Psycho Dream, Griffin, Scurge: Hive, Dino Land, Final Zone, Traysia, Marron's Day, Sunsoft Is Back!, Route-16 Turbo, Abarenbou Tengu & Zombie Nation, Gargoyles Remastered, Top Racer | Generic | Most of these ship the ROM as a plain file. |
| Tomba! 2 | Generic | PS1 disc image. |
| Arcade releases and individual Neo Geo releases | Out of scope | |

## 21. BIOS and boot ROMs

| BIOS | Source | Status |
|---|---|---|
| Game Boy and GBC boot ROMs | Pokémon Stadium series | **Tested** |
| GBA BIOS | Pokémon Box | **Tested** (patched bytes restored) |
| FDS BIOS | Animal Crossing | **Tested** |
| FDS BIOS variants (`1C7AE5D5`, `5E607DCF`, `4DF24A6C`, `0BA8D953`, `6C1BCC70`, `17E30673`, `34E2B2C7`, `7D8F0C3C`) | Various | Recognised by CRC wherever they turn up. |
| PC Engine Super System Card | PSP PC Engine collections | Recognised by your BIOS folder. |
| Intellivision Executive and Graphics ROMs | Intellivision Lives! (PC) | Recognised by your BIOS folder. |
| Atari 5200 BIOS | Atari Vault | Module. |
| Videopac+ G7400 BIOS | Videopac Collection 1 | Module. |
| Pokémon mini BIOS | Pokémon Channel | **Tested** |
| PS1/PS2 BIOS (firmware), Neo Geo BIOS, Mega-CD BIOS (minis) | | Out of scope. |

## 22. Mini consoles

All out of scope.
