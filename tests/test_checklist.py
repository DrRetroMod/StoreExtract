"""Application checklist policy, independent of collection extraction hooks."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from romextractor import checklist, modules, saved


class ChecklistPolicy(unittest.TestCase):
    def collection(self):
        return modules.Collection({'id': 'example', 'match': ['example'],
            'expected': ['Game (USA)'], 'bios': [],
            'inexact': {'Game (USA)': 'A descriptive note is not evidence'}}, '')

    def row(self, **kw):
        r = dict(name='Game (USA)', status='unverified', kind='rom', sources=['Example.iso › game'],
                 extraction='saved', path='/out/game', system='snes')
        r.update(kw)
        return r

    def test_actual_evidence_controls_status(self):
        for changes, want in (({}, 'unverified'), ({'limitations': ['Unresolved samples']}, 'differences'),
                              ({'matched': True, 'limitations': ['Old note']}, 'verified')):
            cv, = checklist.checklists([self.collection()], [self.row(**changes)])
            self.assertEqual(cv['items'][0]['verification'], want)
            self.assertEqual(cv['verification_counts'][want], 1)

    def test_region_and_kind_cannot_fill_wrong_entry(self):
        for changes in ({'name': 'Game (Japan)'}, {'kind': 'bios', 'status': 'bios'}):
            cv, = checklist.checklists([self.collection()], [self.row(**changes)])
            self.assertEqual(cv['found'], 0)
            self.assertEqual(len(cv['extra']), 1)

    def test_found_is_only_counted_in_preview(self):
        for preview, want in ((False, 0), (True, 1)):
            cv, = checklist.checklists([self.collection()], [self.row(extraction='found', preview=preview)])
            self.assertEqual(cv['found'], want)

    def test_additional_programs_remain_distinct(self):
        rows = [self.row(name='AGBJ', system='gba', path='/out/%d.mb' % i) for i in range(2)]
        cv, = checklist.checklists([self.collection()], rows)
        self.assertEqual(len(cv['extra']), 2)
        self.assertEqual(cv['total'], 1)

    def test_unknown_bios_files_do_not_crash_or_claim_verification(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / 'BIOS' / 'Other'
            folder.mkdir(parents=True)
            for i in range(2):
                (folder / ('boot%d.bin' % i)).write_bytes(bytes([i]) * 512)
            rows = saved._by_name(d, set())
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(not checklist.assessment(r)['matched'] for r in rows))

    def test_same_size_replacement_invalidates_saved_identity(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'game.sfc'
            p.write_bytes(b'new')
            row = self.row(path=str(p), size=3, sha1=hashlib.sha1(b'old').hexdigest(), matched=True)
            (Path(d) / saved.REPORT).write_text(json.dumps({'output': d, 'results': [row]}))
            self.assertEqual(saved.earlier(d)['results'], [])
