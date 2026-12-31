"""[volk] Re-parse every stored ingredient with the current parser.

Recipes saved before the English unit support have unit=None and names like
"cups all-purpose flour". This recomputes quantity / unit / name from each
ingredient's original text. A note is kept if it isn't text the parser itself
would have produced from that line, so hand-written notes survive.

Run inside the container:  docker exec zest python scripts/reparse_ingredients.py [--dry-run]
"""
import sqlite3
import sys

sys.path.insert(0, ".")
from app.main import parse_ingredient  # noqa: E402

DB = "data/zest.db"
dry = "--dry-run" in sys.argv

con = sqlite3.connect(DB)
rows = con.execute("SELECT id, text, note, quantity, unit, name FROM ingredients").fetchall()
changed = 0
for iid, text, note, qty, unit, name in rows:
    p = parse_ingredient(text or "")
    note = note or ""
    # Notes the old parser derived come from the text; anything else was typed by a person.
    user_note = note and note.lower() not in (text or "").lower()
    new_note = note if user_note else p["notes"]
    new = (p["quantity"], p["unit"], p["name"] or (text or ""), new_note)
    if new != (qty, unit, name, note):
        changed += 1
        if not dry:
            con.execute("UPDATE ingredients SET quantity=?, unit=?, name=?, note=? WHERE id=?", (*new, iid))
if not dry:
    con.commit()
print(f"{'would update' if dry else 'updated'} {changed} of {len(rows)} ingredients")
