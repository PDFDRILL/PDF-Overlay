"""psoverlay/private.py: the owner's private documents are dropped by folder name before anything inside them is
opened (drillgroup fe33ddee; inkdrill's private.py and tests/test_private.py are the model)."""
import builtins
import hashlib
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "psoverlay"))
sys.path.insert(0, str(ROOT / "tests"))
import private  # noqa: E402

#: a private document whose folder name is known only by its id: the tests name a stand-in folder and give it that role
INVOICE = "Rechnung 2026-07 Kunde (privat) – Scan"


class PrivateIds(unittest.TestCase):
    def test_the_list_is_drillgroups(self):
        self.assertEqual(private.PRIVATE_DOCS,
                         {"lib:9027b2a8b957", "scan-20260723-1130", "scan_20260530_213608"})

    def test_doc_id_is_of_the_name(self):
        self.assertEqual(private.doc_id("2004.05631v1"), "2004.05631v1")
        self.assertEqual(private.doc_id("arxiv.2002.06055"), "arxiv.2002.06055")
        long = "Infineon-motorcontrol_handbook-v01"
        self.assertEqual(private.doc_id(long), "lib:" + hashlib.sha256(long.encode()).hexdigest()[:12])

    def test_private_by_name(self):
        for n in ("scan-20260723-1130", "scan_20260530_213608", "lib_9027b2a8b957-p0003", "lib:9027b2a8b957"):
            self.assertTrue(private.is_private(n), n)
        for n in ("arxiv.2002.06055", "scan-20260723-1131", "lib_9027b2a8b958-p0003", "2004.05631v1"):
            self.assertFalse(private.is_private(n), n)


class NeverOpened(unittest.TestCase):
    """a library with a private folder in it: the walk lists the library and never lists, stats or opens the
    private folder or anything under it"""

    def test_the_private_folder_is_never_opened(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as lib:
            for n in (INVOICE, "arxiv.2002.06055", "2004.05631v1"):
                os.makedirs(os.path.join(lib, n))
                with open(os.path.join(lib, n, n + ".lines.json"), "w") as fh:
                    fh.write("{}")
            bad = os.path.join(lib, INVOICE)
            touched = []

            def guard(real):
                def f(p, *a, **k):
                    if os.fspath(p).startswith(bad):
                        touched.append((real.__name__, os.fspath(p)))
                    return real(p, *a, **k)
                return f
            with mock.patch.object(private, "PRIVATE_DOCS", private.PRIVATE_DOCS | {private.doc_id(INVOICE)}), \
                    mock.patch.object(builtins, "open", guard(builtins.open)), \
                    mock.patch.object(os, "stat", guard(os.stat)), \
                    mock.patch.object(os, "scandir", guard(os.scandir)), \
                    mock.patch.object(os, "listdir", guard(os.listdir)):
                names = private.library_names(lib)
                dirs = private.library_dirs(lib)
                files = private.library_glob(lib, "*.lines.json")
            self.assertEqual(names, ["2004.05631v1", "arxiv.2002.06055"])
            self.assertEqual([d.name for d in dirs], names)
            self.assertEqual([f.parent.name for f in files], names)
            self.assertEqual(touched, [])
            # the other side: without the stand-in on the list, the same walk does reach it
            self.assertIn(INVOICE, [d.name for d in private.library_dirs(lib)])


class EveryLibraryWalkIsFiltered(unittest.TestCase):
    """a file that names the library and walks a root does it through `private`; a library document named by path
    is never a private one"""

    WALK = re.compile(r"\.iterdir\(\)|os\.listdir\(|\.glob\(\s*[\"']\*/|os\.walk\(|os\.scandir\(|\.rglob\(")
    LIBRARY = re.compile(r"pdfdrill-library|PDF_OVERLAY_LIBRARY|--library")

    def test_walkers_import_private(self):
        missing = []
        for p in sorted(list((ROOT / "psoverlay").rglob("*.py")) + list((ROOT / "tests").glob("*.py"))):
            rel = p.relative_to(ROOT).as_posix()
            if rel in ("tests/test_private.py", "psoverlay/private.py"):
                continue
            src = p.read_text(errors="replace")
            if self.LIBRARY.search(src) and self.WALK.search(src) and "import private" not in src:
                missing.append(rel)
        self.assertEqual(missing, [])

    def test_named_library_documents_are_not_private(self):
        import test_lines2pdf
        for rel, _pages in test_lines2pdf.LIBRARY_PDFS:
            self.assertFalse(private.is_private(rel.split("/")[0]), rel)

    def test_the_guard_can_fail(self):
        src = 'L = "~/pdfdrill-library"\nfor d in L.iterdir(): pass\n'
        self.assertTrue(self.LIBRARY.search(src) and self.WALK.search(src))
        self.assertTrue(private.is_private("scan-20260723-1130"))


if __name__ == "__main__":
    unittest.main()
