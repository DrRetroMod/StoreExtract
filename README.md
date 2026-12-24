<h1 align="center"><img src="docs/logo.svg" width="96" alt=""><br>StoreExtract</h1>

> [!WARNING]
> **StoreExtract is in alpha (0.0.3).** It only reads your files and writes to the output folder you choose, but expect rough edges. Most collection modules are still untested against real installs.

Find the games you've installed from **Steam, Epic Games and GOG** and extract the original retro ROMs that compilations ship inside them, such as Castlevania Anniversary Collection, TMNT: The Cowabunga Collection, SNK 40th Anniversary Collection and Mega Man Legacy Collection. Each ROM is confirmed by hash against No-Intro and Redump.

StoreExtract is [RomExtract](https://github.com/DrRetroMod/RomExtract) pointed at your store libraries. It uses RomExtract's engine (`romextractor/`) and window, with collection modules for store games only. Disc images, cartridge dumps and other game files belong to RomExtract.
It adds the store layer (`storeextract/`): library discovery, matching installed games to collections, and an **Installed store games** card on the Extract page.

For games you own. It reads launcher manifests and your install folders, never signs in or downloads game files, and writes only to the output folder.

## Start it

**Mac app.** Download `StoreExtract-<version>-mac.zip` from the [latest release](https://github.com/DrRetroMod/StoreExtract/releases), unzip it and move **StoreExtract** to Applications. It opens in its own window and runs on Apple silicon and Intel Macs with macOS 11 or later, using macOS's own Python (accept the Command Line Tools prompt the first time, if it appears).

The app isn't notarised by Apple yet, so the first time macOS will say it can't check it. Click **Done**, then open System Settings → Privacy & Security, scroll down and click **Open Anyway** next to StoreExtract. You only need to do this once.

**From the source.** You need Python 3 (macOS's own is fine; Windows and Linux work for the command line).

```bash
git clone https://github.com/DrRetroMod/StoreExtract.git
cd StoreExtract
python3 -m storeextract          # opens the window (or double-click StoreExtract.command on a Mac)
```

Switch and Wii images also need `cryptography` (`/usr/bin/python3 -m pip install --user cryptography`); 7-Zip archives need `7zz` (`brew install sevenzip`). Neither is needed for most store games.

In the window, open **Extract**: your installed games that hold ROMs are listed first. Click **Add** (or **Add all games with ROMs**), then **Extract**. Everything else (the collection checklists, Results, Make it match, Settings) is RomExtract's.

## Command line

```bash
python3 -m storeextract list                      # installed games that hold ROMs
python3 -m storeextract list --all --paths        # every installed game found, with folders
python3 -m storeextract extract                   # all matched games → ~/StoreExtract Output
python3 -m storeextract extract --game cowabunga --dry-run
python3 -m storeextract extract --library /Volumes/Games/GOG --store steam
```

| Store | Where it looks |
|---|---|
| Steam | `libraryfolders.vdf` and `appmanifest_*.acf` in every library folder, on every drive |
| Epic Games | the launcher's `Data/Manifests/*.item` files |
| GOG | `goggame-*.info` in `~/GOG Games`, Galaxy and offline-installer folders |
| Anything else | `--library DIR`: each sub-folder is a game |

**Matching.** Each collection lists words that identify it. Short, generic words (`jaws`, `rayman`, `bubsy`) only count when the store title is the collection's own, so *Rayman Legends* isn't scanned as *Rayman 30th Anniversary*. Games with no ROM inside, like DOOM 64, are listed and skipped. `--unmatched` also scans games no collection matches, finding ROMs by header (slow).

**Settings are separate from RomExtract's.** StoreExtract keeps its own settings in `~/Library/Application Support/StoreExtract` and saves to `~/StoreExtract Output`.

**Updates.** Once a day, when the app opens, it asks GitHub for the newest release number and sends nothing else. A newer version is downloaded from this repository, checked, and installed, then the app restarts. You can turn off either step in Settings → Updates. Your settings, collections folder, DATs and keys are never touched. A git checkout is not updated this way; use `git pull`. In the Mac app, updates are installed into `~/Library/Application Support/StoreExtract/app`, so the app itself never changes; downloading a newer app replaces that copy.

**Build the Mac app** (needs Xcode's Command Line Tools): `macos/build.sh` makes `dist/StoreExtract.app` and the release zip.

Per-game status and notes are in [docs/coverage.md](docs/coverage.md), and `python3 -m romextractor collections` lists every module.

## Tests

```bash
python3 -m unittest discover tests
```
