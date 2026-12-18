import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SCHEMA = {
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    'type': 'object',
    'required': ['schema_version', 'receipt_id'],
    'properties': {
        'schema_version': {'const': 'decision_event.v1'},
        'receipt_id': {'type': 'string', 'minLength': 1},
    },
}


def _event(receipt_id):
    return {'schema_version': 'decision_event.v1', 'receipt_id': receipt_id}


def _jsonl(objs):
    return chr(10).join(json.dumps(o, separators=(',', ':'), sort_keys=True) for o in objs) + chr(10)


class IngestCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.schema_path = self.root / 'schema.json'
        self.schema_path.write_text(json.dumps(SCHEMA), encoding='utf-8')
        self.in_path = self.root / 'input.jsonl'
        self.out_path = self.root / 'ledger.jsonl'

    def _write(self, path, text):
        path.write_text(text, encoding='utf-8')

    def _run(self, in_path=None, out_path=None, cwd=None, extra=None):
        cmd = [
            sys.executable,
            '-m',
            'pitstop_truth.ingest',
            '--in',
            str(in_path or self.in_path),
            '--schema',
            str(self.schema_path),
        ]
        if out_path is not None:
            cmd.extend(['--out', str(out_path)])
        if extra:
            cmd.extend(extra)
        env = os.environ.copy()
        env['PYTHONPATH'] = str(REPO_ROOT) + os.pathsep + env.get('PYTHONPATH', '')
        return subprocess.run(
            cmd,
            cwd=str(cwd or REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
        )

    def test_valid_batch_preserves_prefix_order_and_repeats(self):
        prefix = json.dumps({'existing': True}, separators=(',', ':'), sort_keys=True) + chr(10)
        self.out_path.write_text(prefix, encoding='utf-8')
        events = [_event('a'), _event('b'), _event('a')]
        self._write(self.in_path, _jsonl(events))
        proc = self._run(out_path=self.out_path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('OK: ingested 3 receipts', proc.stdout)
        self.assertEqual(self.out_path.read_text(encoding='utf-8'), prefix + _jsonl(events))

    def test_invalid_second_event_leaves_ledger_unchanged_and_retry_matches_clean(self):
        prefix = json.dumps({'existing': True}, separators=(',', ':'), sort_keys=True) + chr(10)
        self.out_path.write_text(prefix, encoding='utf-8')
        first = _event('a')
        bad = {'schema_version': 'decision_event.v1'}
        self._write(self.in_path, _jsonl([first, bad]))
        proc = self._run(out_path=self.out_path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('Line 2', proc.stderr)
        self.assertEqual(self.out_path.read_text(encoding='utf-8'), prefix)

        corrected = [_event('a'), _event('b')]
        self._write(self.in_path, _jsonl(corrected))
        proc2 = self._run(out_path=self.out_path)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)

        clean_input = self.root / 'clean_input.jsonl'
        clean_out = self.root / 'clean_ledger.jsonl'
        clean_input.write_text(_jsonl(corrected), encoding='utf-8')
        clean_out.write_text(prefix, encoding='utf-8')
        proc3 = self._run(in_path=clean_input, out_path=clean_out)
        self.assertEqual(proc3.returncode, 0, proc3.stderr)
        self.assertEqual(self.out_path.read_bytes(), clean_out.read_bytes())

    def test_schema_rejection_leaves_absent_ledger_absent(self):
        self._write(self.in_path, _jsonl([_event('a'), {'schema_version': 'decision_event.v1'}]))
        proc = self._run(out_path=self.out_path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('Line 2', proc.stderr)
        self.assertFalse(self.out_path.exists())

    def test_invalid_json_leaves_absent_ledger_absent(self):
        self._write(self.in_path, _jsonl([_event('a')]) + '{bad' + chr(10))
        proc = self._run(out_path=self.out_path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('invalid JSON', proc.stderr)
        self.assertFalse(self.out_path.exists())

    def test_non_object_event_leaves_absent_ledger_absent(self):
        self._write(self.in_path, '[]' + chr(10))
        proc = self._run(out_path=self.out_path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('event must be an object', proc.stderr)
        self.assertFalse(self.out_path.exists())

    def test_blank_lines_are_skipped(self):
        events = [_event('a'), _event('b')]
        self._write(self.in_path, chr(10) + _jsonl(events) + chr(10))
        proc = self._run(out_path=self.out_path)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('OK: ingested 2 receipts', proc.stdout)
        self.assertEqual(self.out_path.read_text(encoding='utf-8'), _jsonl(events))

    def test_empty_input_is_rejected_without_ledger(self):
        self._write(self.in_path, '')
        proc = self._run(out_path=self.out_path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('missing/empty input', proc.stderr)
        self.assertFalse(self.out_path.exists())

    def test_blank_only_input_is_rejected_without_ledger(self):
        self._write(self.in_path, chr(10) + chr(10))
        proc = self._run(out_path=self.out_path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('no events found', proc.stderr)
        self.assertFalse(self.out_path.exists())

    def test_default_destination(self):
        self._write(self.in_path, _jsonl([_event('a')]))
        work = self.root / 'work'
        work.mkdir()
        proc = self._run(cwd=work)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        default_out = work / 'receipts' / '_ingest' / 'receipts.jsonl'
        self.assertTrue(default_out.exists())
        self.assertEqual(default_out.read_text(encoding='utf-8'), _jsonl([_event('a')]))