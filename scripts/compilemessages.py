"""Compile ``locale/*/LC_MESSAGES/django.po`` into ``django.mo`` without GNU gettext.

Usage:  python scripts/compilemessages.py
"""
import sys
from pathlib import Path

import polib

BASE = Path(__file__).resolve().parent.parent


def main():
    status = 0
    for po_path in (BASE / "locale").glob("*/LC_MESSAGES/django.po"):
        po = polib.pofile(str(po_path))
        missing = [e.msgid for e in po if not e.msgstr and not e.obsolete]
        po.save_as_mofile(str(po_path.with_suffix(".mo")))
        print(f"{po_path.relative_to(BASE)}: {len(po)} entries, {len(missing)} untranslated")
        if missing and "--strict" in sys.argv:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
