"""Pure-Python replacement for ``makemessages`` (gettext tools are not required).

Extracts every translatable string from Python sources and templates and merges them into
``locale/<lang>/LC_MESSAGES/django.po`` (existing translations are preserved).

Usage:  python scripts/makemessages.py [ml]
"""
import ast
import os
import re
import sys
from pathlib import Path

import django
import polib

BASE = Path(__file__).resolve().parent.parent
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")
sys.path.insert(0, str(BASE))
django.setup()

from django.utils.translation.template import templatize  # noqa: E402

GETTEXT_NAMES = {"_", "gettext", "gettext_lazy", "ugettext", "pgettext"}
SKIP_DIRS = {".venv", "venv", "node_modules", "staticfiles", "locale", "__pycache__", ".git", "tests", "scripts"}


def iter_files():
    for root, dirs, files in os.walk(BASE):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith((".py", ".html", ".txt")):
                yield Path(root) / name


def from_python(source, path, found):
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name in GETTEXT_NAMES and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                found.setdefault(node.args[0].value, []).append((str(path.relative_to(BASE)), node.lineno))


_CALL = re.compile(r"""\b(?:gettext|ngettext|pgettext)\(\s*u?(?P<q>['"])(?P<s>(?:\\.|(?!(?P=q)).)*)(?P=q)""")


def from_templatized(py, path, found):
    for lineno, line in enumerate(py.splitlines(), start=1):
        for match in _CALL.finditer(line):
            text = match.group("s").replace("\\'", "'").replace('\\"', '"').replace("\\\\", "\\")
            found.setdefault(text, []).append((str(path.relative_to(BASE)), lineno))


def main():
    lang = sys.argv[1] if len(sys.argv) > 1 else "ml"
    found = {}
    for path in iter_files():
        source = path.read_text(encoding="utf-8-sig")
        if path.suffix == ".py":
            from_python(source, path, found)
        else:
            try:
                py = templatize(source, origin=str(path))
            except Exception as exc:  # pragma: no cover
                print("templatize failed", path, exc)
                continue
            from_templatized(py, path, found)

    po_path = BASE / "locale" / lang / "LC_MESSAGES" / "django.po"
    po_path.parent.mkdir(parents=True, exist_ok=True)
    po = polib.pofile(str(po_path)) if po_path.exists() else polib.POFile()
    po.metadata = po.metadata or {
        "Project-Id-Version": "pravarthana-fund",
        "Language": lang,
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": "nplurals=2; plural=(n != 1);",
    }
    existing = {e.msgid: e for e in po}
    added = 0
    for msgid, places in sorted(found.items()):
        if msgid in existing:
            existing[msgid].occurrences = places[:3]
            existing[msgid].obsolete = False
            continue
        po.append(polib.POEntry(msgid=msgid, msgstr="", occurrences=places[:3]))
        added += 1
    for entry in po:
        if entry.msgid not in found:
            entry.obsolete = True
    po.save(str(po_path))
    untranslated = [e.msgid for e in po if not e.msgstr and not e.obsolete]
    print(f"{len(found)} messages found, {added} new, {len(untranslated)} untranslated -> {po_path}")
    if "--list" in sys.argv:
        for m in untranslated:
            sys.stdout.buffer.write((repr(m) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
