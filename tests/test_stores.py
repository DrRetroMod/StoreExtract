import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from storeextract import stores
from storeextract.matching import match_games
from storeextract.stores import InstalledGame


def g(name, store="steam", path=None):
    return InstalledGame(store, name, path or "/x/" + name)


class Matching(unittest.TestCase):
    def ids(self, name):
        return {m.collection.id for m in match_games([g(name)])}

    def test_specific_titles(self):
        self.assertIn("tmnt-cowabunga", self.ids("Teenage Mutant Ninja Turtles: The Cowabunga Collection"))
        self.assertIn("castlevania-anniversary", self.ids("Castlevania Anniversary Collection"))

    def test_short_keywords_do_not_overmatch(self):
        for name in ("Rayman Legends", "Jaws Unleashed", "Atari Racer Pro", "Collector Simulator", "Half-Life 2"):
            self.assertEqual(self.ids(name), set(), name)

    def test_short_keyword_with_own_title(self):
        self.assertTrue(self.ids("Bubsy Two-Fur"))
        self.assertTrue(self.ids("Gimmick! Special Edition"))

    def test_not_a_rom_flagged(self):
        m = match_games([g("DOOM 64", "epic")])
        self.assertTrue(m and not m[0].extractable)


class Discovery(unittest.TestCase):
    def test_vdf_and_steam(self):
        with tempfile.TemporaryDirectory() as t:
            lib2 = os.path.join(t, "Other")
            for base in (t, lib2):
                os.makedirs(os.path.join(base, "steamapps/common/Game"))
            with open(os.path.join(t, "steamapps/libraryfolders.vdf"), "w") as f:
                f.write('"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n'
                        % (t, lib2))
            with open(os.path.join(lib2, "steamapps/appmanifest_1.acf"), "w") as f:
                f.write('"AppState"\n{\n\t"appid"\t"1"\n\t"name"\t"Some Game"\n\t"installdir"\t"Game"\n}\n')
            got = stores.steam_games([t])
            self.assertEqual([(x.name, x.store_id) for x in got], [("Some Game", "1")])
            self.assertTrue(got[0].path.endswith("Other/steamapps/common/Game"))

    def test_epic(self):
        with tempfile.TemporaryDirectory() as t:
            inst = os.path.join(t, "Install")
            os.makedirs(inst)
            with open(os.path.join(t, "a.item"), "w") as f:
                json.dump({"DisplayName": "Wonder Boy", "AppName": "abc", "InstallLocation": inst}, f)
            self.assertEqual([x.name for x in stores.epic_games([t])], ["Wonder Boy"])

    def test_gog(self):
        with tempfile.TemporaryDirectory() as t:
            d = os.path.join(t, "ZAMN")
            os.makedirs(d)
            with open(os.path.join(d, "goggame-1.info"), "w") as f:
                json.dump({"name": "Zombies Ate My Neighbors", "gameId": "1"}, f)
            self.assertEqual([x.name for x in stores.gog_games([t])], ["Zombies Ate My Neighbors"])


if __name__ == "__main__":
    unittest.main()


class PackMediaSkip(unittest.TestCase):
    def test_media_members_are_not_read(self):
        import io, zipfile
        from romextractor import containers
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.writestr("art/a.png", b"x" * 100)
            z.writestr("audio/a.ogg", b"x" * 100)
            z.writestr("roms/game.nes", b"NES\x1a" + b"x" * 100)
        data = buf.getvalue()

        class B:
            size = len(data)
            def open(self): return io.BytesIO(data)
            def read(self, o, n): return data[o:o + n]
            def slice(self, o, n, name): return (name, n)
        got = containers._zip_children(B(), None, skip_media=True)
        self.assertEqual([g[0] for g in got], ["roms/game.nes"])
        self.assertEqual(len(containers._zip_children(B(), None)), 3)


class ExpandInputs(unittest.TestCase):
    def test_only_games_with_known_roms_are_scanned(self):
        import tempfile
        from storeextract.scan import expand_inputs
        with tempfile.TemporaryDirectory() as d:
            for g in ("Atari Vault", "Some Shooter", "Another RPG"):
                os.makedirs(os.path.join(d, "common", g))
                open(os.path.join(d, "common", g, "x.bin"), "wb").write(b"x" * 100)
            logs = []
            got = expand_inputs([os.path.join(d, "common")], logs.append)
            self.assertEqual([os.path.basename(p) for p in got], ["Atari Vault"])
            self.assertTrue(any("not looked at" in m for m in logs))
            # one game folder given directly stays as it is; a plain file is untouched
            self.assertEqual(expand_inputs([os.path.join(d, "common", "Atari Vault")]),
                             [os.path.join(d, "common", "Atari Vault")])
            f = os.path.join(d, "rom.nes")
            open(f, "wb").write(b"x")
            self.assertEqual(expand_inputs([f]), [f])


class PortsSidebar(unittest.TestCase):
    def test_families_listed_and_marked_found_from_the_last_search_or_saved_report(self):
        from storeextract import ports, ui
        t = ui.ports_table()
        fam = {f["name"]: f for f in t["families"]}
        self.assertIn("Doom", fam)
        self.assertIn("Tomb Raider", fam)
        self.assertFalse(any(r["found"] for f in t["families"] for r in f["releases"]))
        rel = next(r for r in ports.load_table() if r.family == "Doom")
        ports.LAST_FOUND[:] = [ports.Found(rel, [ports.Hit("/x/doom.wad", 0)])]
        try:
            doom = {f["name"]: f for f in ui.ports_table()["families"]}["Doom"]
            self.assertEqual([r["title"] for r in doom["releases"] if r["found"]], [rel.title])
        finally:
            ports.LAST_FOUND[:] = []
