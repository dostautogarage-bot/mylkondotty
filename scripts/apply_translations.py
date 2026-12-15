"""Fill locale/ml/LC_MESSAGES/django.po from scripts/ml_translations.py and compile django.mo.

Usage:  python scripts/makemessages.py ml && python scripts/apply_translations.py
"""
import re
import sys
from pathlib import Path

import polib

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "scripts"))
from ml_translations import ML  # noqa: E402

PLACEHOLDER = re.compile(r"%\(\w+\)s")


def main():
    po_path = BASE / "locale" / "ml" / "LC_MESSAGES" / "django.po"
    po = polib.pofile(str(po_path))
    missing, mismatched = [], []
    for entry in po:
        if entry.obsolete:
            continue
        text = ML.get(entry.msgid)
        if text is None:
            if not entry.msgstr:
                missing.append(entry.msgid)
            continue
        if sorted(PLACEHOLDER.findall(entry.msgid)) != sorted(PLACEHOLDER.findall(text)):
            mismatched.append(entry.msgid)
            continue
        entry.msgstr = text
    po.save(str(po_path))
    po.save_as_mofile(str(po_path.with_suffix(".mo")))
    print(f"translated={sum(1 for e in po if e.msgstr)} missing={len(missing)} placeholder-mismatch={len(mismatched)}")
    for m in missing + mismatched:
        sys.stdout.buffer.write(("  ! " + m + "\n").encode("utf-8"))
    return 1 if (missing or mismatched) else 0


if __name__ == "__main__":
    sys.exit(main())
