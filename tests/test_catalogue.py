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
