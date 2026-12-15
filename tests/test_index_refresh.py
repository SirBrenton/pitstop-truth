"""Receiver-owned synthetic regression. Run with python3 -IB -m unittest discover -s tests."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

WRITER = Path(__file__).resolve().parents[1] / 'scripts' / 'add_to_index.py'
BASE = dict(id='sample', date='2026-09-30', repo='example/project',
            source_url='https://example.invalid/a', path='receipts/sample/receipt.json')
LINK = dict(evidence_status='qualified', correction_id='PTC-2026-09-30-sample-check',
            correction_path='corrections/2026/09/PTC-2026-09-30-sample-check/correction.json')

class Refresh(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.index = Path(tmp.name)/'index.json'
        self.write([])
        self.assertEqual(self.invoke().returncode, 0)
        self.entry, = self.rows()
        self.other = dict(self.entry,id='other',path='receipts/other/receipt.json')
        self.qualified = dict(self.entry,**LINK)
        self.write([self.qualified,self.other])

    def write(self,rows):
        self.index.write_text(json.dumps(dict(schema_version='index.v0',receipts=rows)))

    def rows(self):
        return json.loads(self.index.read_bytes())['receipts']

    def invoke(self,**changes):
        flags = [v for k,x in dict(BASE,**changes).items() for v in ('--'+k.replace('_','-'),x)]
        return subprocess.run([sys.executable,'-IB',str(WRITER),*flags],cwd=self.index.parent,
                              capture_output=True,timeout=5)

    def reject(self,**changes):
        before=self.index.read_bytes()
        self.assertGreater(self.invoke(**changes).returncode,0)
        self.assertEqual(self.index.read_bytes(),before)

    def test_plain(self):
        self.write([self.entry,self.other])
        self.assertEqual(self.invoke(signal='fresh').returncode,0)
        self.assertCountEqual(self.rows(),[dict(self.entry,signals=['fresh']),self.other])

    def test_refresh(self):
        for _ in range(2):
            self.assertEqual(self.invoke(signal='fresh').returncode,0)
            self.assertCountEqual(self.rows(),[dict(self.qualified,signals=['fresh']),self.other])

    def test_conflicts(self):
        for changes in [dict(source_url='https://example.invalid/b'),dict(repo='other/project'),
                        dict(path='receipts/different/receipt.json')]:
            with self.subTest(**changes):
                self.write([self.qualified,self.other])
                self.reject(**changes)

    def test_duplicates(self):
        for pair in ([self.entry,self.qualified],[self.qualified,self.entry],[self.entry,self.entry]):
            with self.subTest(pair=pair):
                self.write([*pair,self.other])
                self.reject()


    def test_blank_targets_and_equal_blank_identities(self):
        for v in ('', '  ', '\t'):
            self.write([self.qualified, self.other])
            self.reject(id=v)
            for key in ('source_url', 'repo', 'path'):
                with self.subTest(key=key, value=v):
                    self.write([dict(self.qualified, **{key: v}), self.other])
                    self.reject(**{key: v})

    def test_incomplete_or_invalid_metadata(self):
        for key in LINK:
            for value in ('', None, False, 12, '   ', [], {}):
                with self.subTest(key=key, value=value):
                    self.write([dict(self.qualified, **{key: value}), self.other])
                    self.reject()
            self.write([{k: v for k, v in self.qualified.items() if k != key}, self.other])
            self.reject()

    def test_insert_preserves_other_rows(self):
        self.assertEqual(self.invoke(id='new').returncode, 0)
        self.assertEqual(self.rows(), [self.qualified, self.other, dict(self.entry, id='new')])


if __name__ == '__main__':
    unittest.main(verbosity=2)
