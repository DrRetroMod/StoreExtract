"""Names for observed extraction bytes. Kept outside the verification databases."""
import json
from pathlib import Path

with (Path(__file__).parent / 'data' / 'unverified.json').open(encoding='utf-8') as stream:
    COLLECTIONS = json.load(stream)

NAMES = {digest: name for entries in COLLECTIONS.values() for digest, name in entries.items()}


LIMITATIONS = {
    "501f7de781b7689ab05fed956c4b65c4affc174c":
        "SNES sound was rebuilt, but the resulting ROM differs from the cartridge reference",
}


def named_row(row):
    name = NAMES.get(row.get('sha1'))
    if row.get('status') == 'unverified':
        if name and name != row['name']:
            row = dict(row, name=name, aka=[row['name']] + list(row.get('aka') or []))
        limitation = LIMITATIONS.get(row.get('sha1'))
        if limitation and not row.get('limitations'):
            row = dict(row, limitations=[limitation])
    return row
