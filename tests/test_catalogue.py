import hashlib
import unittest
from unittest.mock import patch
from romextractor import catalogue, modules
from romextractor.scanner import Scanner
from romextractor.blob import BytesBlob
from romextractor.crypto import Keyring
from romextractor.db import HashDB


class Catalogue(unittest.TestCase):
    def test_name_does_not_verify_or_change_bytes(self):
        data = b'x' * 128
        digest = hashlib.sha1(data).hexdigest()
        sc = Scanner(HashDB(), Keyring(), log=lambda _: None)
        with patch.dict(catalogue.NAMES, {digest: 'Observed program'}):
            sc._emit(data, 'gbamb', 'unverified', None, BytesBlob(data, 'child'), title='AGBJ')
        f, = sc.found.values()
        self.assertEqual(f.data, data)
        self.assertFalse(f.to_dict()['matched'])
        self.assertIn('Observed program', f.filename())
        self.assertIn('unverified', f.filename())
        self.assertIn('_Unverified', f.folder())

    def test_saved_and_missing_from_observed_release(self):
        coll = next(c for c in modules.load_collections() if c.id == 'animal-crossing-gc')
        digest = next(iter(catalogue.COLLECTIONS[coll.id]))
        row = dict(sha1=digest, name='AGBJ', kind='rom', status='unverified',
                   extraction='saved', sources=['Animal Crossing (Europe).rvz › child'])
        cv, = modules.checklists([coll], [row])
        additional = [i for i in cv['contents'] if i.get('additional')]
        self.assertEqual((cv['additional_found'], cv['additional_total']), (1, 20))
        self.assertEqual(len(additional), 20)
        found, = [i for i in additional if i['found']]
        self.assertEqual(found['name'], catalogue.NAMES[digest])
        self.assertFalse(found['matched'])
        self.assertEqual(sum(i['name'] == 'Famicom Disk System BIOS' for i in cv['contents']), 1)

    def test_animal_crossing_checklist_sorted_by_system_before_and_after_extraction(self):
        coll = next(c for c in modules.load_collections() if c.id == 'animal-crossing-gc')
        row = dict(name='Other download', kind='rom', status='unverified', system='gbamb',
                   sources=['Animal Crossing (Europe).rvz › download'])
        for rows in ([], [row]):
            cv, = modules.checklists([coll], rows)
            systems = [item['system'] for item in cv['contents']]
            self.assertEqual(systems, ['nes'] * 18 + ['fds'] * 2 + ['gbamb'] * (35 + len(rows)))
            for sid in set(systems):
                names = [item['name'] for item in cv['contents'] if item['system'] == sid]
                self.assertEqual(names, sorted(names, key=str.casefold))

    def test_catalogued_as_found_copy_stays_with_restored_item(self):
        coll = next(c for c in modules.load_collections() if c.id == 'animal-crossing-gc')
        digest = next(d for d, n in catalogue.COLLECTIONS[coll.id].items() if n.endswith('BIOS'))
        row = dict(sha1='restored', name='Famicom Disk System BIOS', kind='bios', status='bios',
                   as_found={'sha1': digest}, sources=['Animal Crossing (Europe).rvz › noise.bin'])
        cv, = modules.checklists([coll], [row])
        bios, = [i for i in cv['contents'] if i['name'] == row['name']]
        self.assertTrue(bios['found'])
        self.assertEqual(bios['copies'], [row['as_found']])
        self.assertEqual(cv['additional_total'], 20)
