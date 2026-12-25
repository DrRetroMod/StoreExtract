import hashlib
import json
import os
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from storeextract import ports
from storeextract.ports import Release


def entry(data, name=None, sha=True):
    e = {"size": len(data), "crc": "%08x" % (zlib.crc32(data) & 0xFFFFFFFF)}
    if name:
        e["name"] = name
    if sha:
        e["sha1"] = hashlib.sha1(data).hexdigest()
    return e


class Ports(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        self.doom = b"IWAD" + os.urandom(300_000)
        self.grp = os.urandom(200_000)
        self.table = [
            Release("doom-kex", "Doom", "KEX", "Doom", ["GZDoom"], [entry(self.doom, "doom.wad")]),
            Release("duke", "Duke Nukem 3D", "Original", "Duke Nukem 3D", ["EDuke32"],
                    [entry(self.grp, None, False)], companions=["SOUNDS.RFF"], siblings=["*.ART"]),
        ]

    def write(self, rel, data):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_finds_by_hash_not_name(self):
        real = self.write("Doom/rerelease/DOOM.WAD", self.doom)
        self.write("Mods/doom.wad", b"PWAD" + os.urandom(self.doom.__len__() - 4))   # same name and size, wrong bytes
        found = ports.scan([self.root], self.table)
        self.assertEqual([(f.release.id, [h.path for h in f.hits]) for f in found], [("doom-kex", [real])])
        self.assertTrue(found[0].complete)

    def test_crc_only_entry_and_companions(self):
        main = self.write("Duke/DUKE3D.GRP", self.grp)
        self.write("Duke/SOUNDS.RFF", b"x")
        self.write("Duke/TILES000.ART", b"y")
        self.write("Duke/other.txt", b"z")
        f = ports.scan([self.root], self.table)[0]
        self.assertEqual([h.path for h in f.hits], [main])
        self.assertEqual(sorted(os.path.basename(p) for p in f.extras), ["SOUNDS.RFF", "TILES000.ART"])

    def test_unknown_iwad_kept_unverified(self):
        self.write("New/new.wad", b"IWAD" + os.urandom(200_000))
        self.write("New/mod.wad", b"PWAD" + os.urandom(200_000))
        found = ports.scan([self.root], self.table)
        self.assertEqual([(f.release, f.unverified_name) for f in found], [(None, "new.wad")])

    def test_extract_dry_run_and_copy(self):
        self.write("Doom/DOOM.WAD", self.doom)
        out = os.path.join(self.root, "out")
        found = ports.scan([os.path.join(self.root, "Doom")], self.table)
        rep = ports.extract(found, out, dry_run=True, log=lambda m: None)
        self.assertFalse(os.path.exists(out))
        self.assertEqual(rep["files"][0]["state"], "would copy")
        rep = ports.extract(found, out, log=lambda m: None)
        dest = rep["files"][0]["dest"]
        self.assertTrue(dest.endswith(os.path.join("Ports", "Doom", "Doom (KEX)", "DOOM.WAD")))
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), self.doom)
        self.assertEqual(ports.extract(found, out, log=lambda m: None)["files"][0]["state"], "already there")

    def test_shared_file_is_linked_once(self):
        self.write("D/extras.wad", self.doom)
        a = Release("a", "A", "KEX", "Doom", [], [entry(self.doom, "extras.wad")])
        b = Release("b", "B", "KEX", "Doom", [], [entry(self.doom, "extras.wad"), entry(b"nope", "b.wad")])
        found = ports.scan([self.root], [a, b])
        out = os.path.join(self.root, "out")
        rep = ports.extract(found, out, log=lambda m: None)
        self.assertEqual(sorted(f["state"] for f in rep["files"]), ["linked", "saved"])

    def test_md5_only_entries_and_optional_files(self):
        a, b = os.urandom(5000), os.urandom(6000)
        ea = {"name": "main.hog", "size": len(a), "md5": hashlib.md5(a).hexdigest()}
        eb = {"name": "extra.mvl", "size": len(b), "md5": hashlib.md5(b).hexdigest(), "optional": True}
        r = Release("d", "D", "GOG", "Descent", [], [ea, eb])
        self.write("g/main.hog", a)
        f = ports.scan([self.root], [r])[0]
        self.assertTrue(f.complete)
        self.assertEqual(f.count, "1/1")
        self.write("g/extra.mvl", b)
        f = ports.scan([self.root], [r])[0]
        self.assertEqual((f.complete, f.count), (True, "1/1+1"))
        # a wrong main file is not a match even if the optional one is
        os.remove(os.path.join(self.root, "g", "main.hog"))
        self.write("g/main.hog", os.urandom(len(a)))
        self.assertTrue(not ports.scan([self.root], [r]) or not ports.scan([self.root], [r])[0].complete)

    def test_unknown_grp_and_hog_kept(self):
        self.write("x/mystery.grp", b"KenSilverman" + os.urandom(200_000))
        self.write("x/descent3.hog", b"DHF" + os.urandom(200_000))
        self.write("x/other.grp", b"NOPE" + os.urandom(200_000))
        names = sorted(f.unverified_name for f in ports.scan([self.root], self.table))
        self.assertEqual(names, ["descent3.hog", "mystery.grp"])

    def test_inno_listing_parser(self):
        from unittest import mock
        text = (' - "doom.wad" [en-US] (12.4 MiB) MD5 3b37188f6337f15718b617c16e6e7a9c\n'
                ' - "m1/CONFIG.SOD" [en-US], "CONFIG.WL6" [en-US] (522 B) SHA-1 ' + "a" * 40 + '\n'
                ' - "DOSBOX/SDL.dll" (437 KiB) MD5 52726f9e11c4f2af64033ee17dae1fce\n'
                ' - "x/empty.txt" (0 B)\n')
        with mock.patch.object(ports, "inno_tool", return_value="innoextract"), \
                mock.patch.object(ports.subprocess, "run", return_value=mock.Mock(stdout=text)):
            got = ports.inno_list("setup.exe")
        self.assertEqual([(g["names"][0], g["hashkey"]) for g in got],
                         [("doom.wad", "md5"), ("m1/CONFIG.SOD", "sha1"), ("DOSBOX/SDL.dll", "md5"),
                          ("x/empty.txt", None)])
        self.assertEqual(got[1]["names"], ["m1/CONFIG.SOD", "CONFIG.WL6"])

    def test_files_found_inside_an_installer_without_unpacking(self):
        from unittest import mock
        data = os.urandom(3000)
        e = {"name": "game.wad", "size": len(data), "md5": hashlib.md5(data).hexdigest()}
        r = Release("g", "G", "GOG", "Doom", [], [e])
        self.write("pkg/setup_g.exe", b"MZ" + b"Inno Setup Setup Data" + os.urandom(300_000))
        listing = [{"names": ["app/game.wad"], "hashkey": "md5", "hash": e["md5"]},
                   {"names": ["app/other.wad"], "hashkey": "md5", "hash": "0" * 32}]
        with mock.patch.object(ports, "inno_tool", return_value="innoextract"), \
                mock.patch.object(ports, "inno_list", return_value=listing):
            found = ports.scan([self.root], [r])
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].complete)
        self.assertTrue(ports.is_virtual(found[0].hits[0].path))
        rows = ports.plan(found, os.path.join(self.root, "out"))
        self.assertTrue(rows[0]["dest"].endswith(os.path.join("G (GOG)", "game.wad")))
        self.assertIn("\u25b8", found[0].to_dict()["files"][0])

    def test_table_is_well_formed(self):
        table = ports.load_table()
        self.assertGreater(len(table), 80)
        self.assertEqual(len({r.id for r in table}), len(table))
        for r in table:
            for f in r.files:
                self.assertTrue(f.get("crc") or f.get("sha1") or f.get("md5"), r.id)
                if f.get("crc"):
                    self.assertRegex(f["crc"], r"^[0-9a-f]{8}$")
                self.assertTrue(f.get("size") or f.get("name"), r.id)
        ids = {r.id for r in table}
        self.assertTrue({"doom-v1-9", "doom-ii-hell-on-earth-v1-9"} <= ids)


if __name__ == "__main__":
    unittest.main()


class ToolPath(unittest.TestCase):
    def test_innoextract_found_outside_a_bare_path(self):
        from unittest import mock
        with mock.patch.object(ports.shutil, "which", return_value=None), \
                mock.patch.object(ports.os.path, "isfile", side_effect=lambda p: p == "/opt/homebrew/bin/innoextract"), \
                mock.patch.object(ports.os, "access", return_value=True):
            self.assertEqual(ports.inno_tool(), "/opt/homebrew/bin/innoextract")


class UnknownBuilds(unittest.TestCase):
    def test_unknown_build_goes_with_the_game_its_name_belongs_to(self):
        import tempfile
        f = ports.Found(None, [ports.Hit("/x/DOOM64.WAD", 0, False)], unverified_name="DOOM64.WAD")
        g = ports.Found(None, [ports.Hit("/x/mystery.wad", 0, False)], unverified_name="mystery.wad")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "DOOM64.WAD")
            open(p, "wb").write(b"IWAD" + b"x" * 50)
            f.hits[0].path = p
            g.hits[0].path = p
            rows = ports.plan([f, g], os.path.join(d, "out"))
        self.assertIn(os.path.join("Doom 64", "_Unverified"), rows[0]["dest"])
        self.assertNotIn("Doom 64", rows[1]["dest"])


class InstallerExtras(unittest.TestCase):
    def test_siblings_in_the_same_installer_folder_come_with_the_anchor_file(self):
        listing = [{"names": ["m1/GAMEMAPS.SOD"]}, {"names": ["m1/VSWAP.SOD"]}, {"names": ["m1/Spear.exe"]},
                   {"names": ["VSWAP.WL6"]}, {"names": ["m1/CONFIG.SOD", "CONFIG.WL6"]}]
        r = Release("s", "Spear", "Original", "Wolf", [], [], siblings=["*.SOD"])
        self.assertEqual(sorted(ports._installer_extras(r, "m1/GAMEMAPS.SOD", listing)),
                         ["m1/CONFIG.SOD", "m1/VSWAP.SOD"])

    def test_release_files_can_name_where_they_are_saved(self):
        e = {"name": "LEVEL1.PHD", "dest": "DATA/LEVEL1.PHD", "md5": "0" * 32}
        r = Release("t", "Tomb Raider I", "Remastered", "Tomb Raider", [], [e])
        f = ports.Found(r, [ports.Hit("/x/setup.exe" + ports.SEP + "1/DATA/LEVEL1.PHD", 0)])
        rows = ports.plan([f], "/o")
        self.assertTrue(rows[0]["dest"].endswith(os.path.join("Tomb Raider I (Remastered)", "DATA", "LEVEL1.PHD")))


class FolderGames(unittest.TestCase):
    """Half-Life has no per-file hash list: its folders are recognised by layout and copied whole."""

    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.tbl = ports.load_table()

    def put(self, rel, data=b"x"):
        p = os.path.join(self.d, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(data)

    def test_half_life_folders_found_and_copied_without_programs(self):
        for f in ("valve/liblist.gam", "valve/halflife.wad", "valve/maps/c1a0.bsp", "valve/sound/a.wav",
                  "valve/cl_dlls/client.dll", "valve/config.cfg", "gearbox/liblist.gam", "gearbox/pak0.pak",
                  "hl.exe", "other/liblist.gam"):
            self.put("Half-Life/" + f)
        found = ports.scan([self.d], self.tbl)
        titles = sorted(f.release.title for f in found)
        self.assertEqual(titles, ["Half-Life", "Half-Life: Opposing Force"])
        self.assertTrue(all(f.complete and not f.hits[0].verified for f in found))
        out = os.path.join(self.d, "out")
        rows = ports.plan(found, out)
        dests = sorted(os.path.relpath(r["dest"], os.path.join(out, "Ports", "Half-Life")) for r in rows)
        self.assertEqual(dests, sorted(["valve/liblist.gam", "valve/halflife.wad", "valve/maps/c1a0.bsp",
                                        "valve/sound/a.wav", "gearbox/liblist.gam", "gearbox/pak0.pak"]))
        self.assertFalse(any(r["verified"] for r in rows))

    def test_a_valve_folder_without_halflife_wad_is_not_half_life(self):
        self.put("Mod/valve/liblist.gam")
        self.assertEqual(ports.scan([self.d], self.tbl), [])


class DosGames(unittest.TestCase):
    """ScummVM and DOSBox games: the game's files without the emulator beside them."""

    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()

    def put(self, rel, data=b"x"):
        p = os.path.join(self.d, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(data)

    def test_kind_of_only_counts_shipped_emulators(self):
        from storeextract import dosgames as dg
        self.assertEqual(dg.kind_of(["Common/ScummVM/scummvm.exe", "orig/00.LFL"]), "ScummVM")
        self.assertEqual(dg.kind_of(["DOSBOX/DOSBox.exe", "GAME.EXE"]), "DOSBox")
        self.assertEqual(dg.kind_of(["dosbox_arena.conf", "ARENA.BAT"]), "DOSBox")
        self.assertIsNone(dg.kind_of(["Game/DOSBOX/DOSBox.exe"]))         # a library of games is not one game
        self.assertIsNone(dg.kind_of(["data.pak", "game.exe"]))

    def test_wanted_drops_the_emulator_and_launcher(self):
        from storeextract import dosgames as dg
        for gone in ("DOSBOX/SDL.dll", "app/DOSBOX/DOSBox.exe", "Common/ScummVM/scummvm.exe", "Launcher.exe",
                     "fuel.json", "goggame-123.info", "tmp/EULA.txt", "app/__support/x.exe", "app/PICS/"):
            self.assertFalse(dg.wanted(gone), gone)
        for kept in ("GLOBAL.BSA", "app/LOG.65", "DAGGER.EXE", "dosbox_arena.conf", "original/00.LFL"):
            self.assertTrue(dg.wanted(kept), kept)

    def test_pretty_name_from_installer(self):
        from storeextract import dosgames as dg
        self.assertEqual(dg._pretty("setup_wolfenstein_3d_1.4_(58806).exe"), "Wolfenstein 3D")
        self.assertEqual(dg._pretty("setup_i_have_no_mouth_and_i_must_scream_gog-3_(77558).exe"),
                         "I Have No Mouth And I Must Scream")

    def test_installed_scummvm_game_copied_without_scummvm(self):
        from storeextract import dosgames as dg
        for f in ("Lib/Maniac Mansion/Common/ScummVM/scummvm.exe", "Lib/Maniac Mansion/Launcher.exe",
                  "Lib/Maniac Mansion/original/00.LFL", "Lib/Maniac Mansion/maniac-v1.ini",
                  "Lib/Other Game/data.bin"):
            self.put(f)
        found = dg.scan([os.path.join(self.d, "Lib")])
        self.assertEqual([(f.release.family, f.release.title) for f in found], [("ScummVM", "Maniac Mansion")])
        rows = ports.plan(found, os.path.join(self.d, "out"))
        rel = sorted(os.path.relpath(r["dest"], os.path.join(self.d, "out", "Ports", "ScummVM", "Maniac Mansion"))
                     for r in rows)
        self.assertEqual(rel, ["maniac-v1.ini", "original/00.LFL"])

    def test_installer_files_listed_and_laid_out_without_app_prefix(self):
        from unittest import mock
        from storeextract import dosgames as dg
        self.put("GOG/Arena/setup_arena_1.07_(1).exe", b"x" * 300_000)
        listing = [{"names": [n], "hashkey": None, "hash": None} for n in (
            "DOSBOX/DOSBox.exe", "DOSBOX/SDL.dll", "GLOBAL.BSA", "app/LOG.65", "tmp/EULA.txt", "app/PICS/")]
        listing.append({"names": ["SPELLSG.65", "SPELLS.LST"], "hashkey": None, "hash": None})
        with mock.patch.object(ports, "inno_tool", return_value="x"), \
                mock.patch.object(ports, "looks_like_inno", return_value=True), \
                mock.patch.object(ports, "inno_list", return_value=listing):
            found = dg.scan([os.path.join(self.d, "GOG")])
        self.assertEqual([(f.release.family, f.release.title) for f in found], [("DOSBox", "Arena")])
        rows = ports.plan(found, os.path.join(self.d, "out"))
        names = sorted(os.path.relpath(r["dest"], os.path.join(self.d, "out", "Ports", "DOSBox", "Arena"))
                       for r in rows)
        self.assertEqual(names, ["GLOBAL.BSA", "LOG.65", "SPELLS.LST", "SPELLSG.65"])


class DosOverlap(unittest.TestCase):
    def test_game_a_source_port_covers_is_not_copied_again(self):
        from storeextract import dosgames as dg
        rel = ports.Release("r", "Doom", "x", "Doom", ["GZDoom"], [{"name": "doom.wad"}])
        tree = {"folder": "G", "exclude": []}
        inst = dg.ports.Release("dos-dosbox-g", "G", "Original", "DOSBox", [], [], tree=tree)
        taken = [ports.Found(rel, [ports.Hit("/lib/setup.exe" + ports.SEP + "doom.wad", 0)])]
        same = ports.Found(inst, [ports.Hit("/lib/setup.exe" + ports.SEP + "GAME.EXE", 0)])
        other = ports.Found(inst, [ports.Hit("/lib/other.exe" + ports.SEP + "GAME.EXE", 0)])
        self.assertTrue(dg._covered(same, taken))
        self.assertFalse(dg._covered(other, taken))
        d = os.path.realpath(tempfile.mkdtemp())
        taken = [ports.Found(rel, [ports.Hit(os.path.join(d, "g", "doom.wad"), 0)])]
        self.assertTrue(dg._covered(ports.Found(inst, [ports.Hit(os.path.join(d, "g"), 0)]), taken))
        self.assertFalse(dg._covered(ports.Found(inst, [ports.Hit(os.path.join(d, "h"), 0)]), taken))


class DosInstallerFolder(unittest.TestCase):
    def test_installers_sharing_a_folder_are_separate_games(self):
        from unittest import mock
        from storeextract import dosgames as dg
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "GOG", "DOOM"))
        for n in ("setup_final_doom_1.9_(1).exe", "setup_the_ultimate_doom_1.9_(2).exe"):
            open(os.path.join(d, "GOG", "DOOM", n), "wb").write(b"x" * 300_000)
        listing = [{"names": [n], "hashkey": None, "hash": None} for n in ("DOSBOX/DOSBox.exe", "GAME.EXE")]
        with mock.patch.object(ports, "inno_tool", return_value="x"), \
                mock.patch.object(ports, "looks_like_inno", return_value=True), \
                mock.patch.object(ports, "inno_list", return_value=listing):
            found = dg.scan([os.path.join(d, "GOG")])
        self.assertEqual(sorted(f.release.title for f in found), ["Final Doom", "The Ultimate Doom"])
        self.assertFalse(dg.wanted("dependencies/DirectX/x.cab"))
