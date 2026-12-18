'''Validate decision_event.v1 JSONL and append to a truth ledger JSONL.

Validation guarantee: the complete input is validated before the output
ledger is created or appended. A JSON, object-type, or schema rejection
leaves existing ledger bytes unchanged and leaves an absent ledger absent.
Validated records are staged on disk, so memory use stays bounded relative
to the input batch size.
'''
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any, Dict

from .schema_validate import (
    SchemaValidationError,
    iter_jsonl,
    load_schema,
    validate_against_schema,
)


def _ensure_parent(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)


def _serialize_jsonl(obj: Dict[str, Any]) -> str:
    return json.dumps(obj, separators=(',', ':'), sort_keys=True) + chr(10)


def _append_staged(out_path: Path, staging: Any) -> None:
    _ensure_parent(out_path)
    staging.seek(0)
    with out_path.open('a', encoding='utf-8') as f:
        while True:
            chunk = staging.read(65536)
            if not chunk:
                break
            f.write(chunk)


def main() -> int:
    ap = argparse.ArgumentParser(
        prog='pitstop-truth ingest',
        description='Validate decision_event.v1 JSONL and append to a truth ledger JSONL.',
    )
    ap.add_argument('--in', dest='in_path', required=True, help='Input receipts JSONL path')
    ap.add_argument('--schema', dest='schema_path', required=True, help='decision_event.v1 schema path')
    ap.add_argument(
        '--out',
        dest='out_path',
        default='receipts/_ingest/receipts.jsonl',
        help='Output ledger JSONL path (default: receipts/_ingest/receipts.jsonl)',
    )
    ap.add_argument('--fail-fast', action='store_true', default=True, help='Fail on first invalid line (default: true)')

    args = ap.parse_args()

    in_path = Path(args.in_path)
    schema_path = Path(args.schema_path)
    out_path = Path(args.out_path)

    if not in_path.exists() or in_path.stat().st_size == 0:
        raise SystemExit(f'ERROR: missing/empty input: {in_path}')
    if not schema_path.exists():
        raise SystemExit(f'ERROR: missing schema: {schema_path}')

    schema = load_schema(schema_path)

    n = 0
    with tempfile.TemporaryFile(mode='w+', encoding='utf-8', newline='') as staging:
        try:
            for line_no, obj in iter_jsonl(in_path):
                validate_against_schema(obj, schema=schema, line_no=line_no)
                staging.write(_serialize_jsonl(obj))
                n += 1
        except SchemaValidationError as e:
            raise SystemExit(f'SCHEMA ERROR: {e}') from e

        if n == 0:
            raise SystemExit(f'ERROR: no events found (empty JSONL): {in_path}')

        _append_staged(out_path, staging)

    print(f'OK: ingested {n} receipts -> {out_path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())