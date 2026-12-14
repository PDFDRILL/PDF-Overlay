"""psoverlay/private.py: listed documents are dropped by folder name before anything inside them is opened"""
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

#: a made-up folder name, listed by its id
INVOICE = "Rechnung 2026-07 Kunde (privat) – Scan"


#: made-up folder names; tests never read the local list
DATED = ("scan-19990101-0101", "scan_19990101_010101")
IDS = ("lib:" + hashlib.sha256(INVOICE.encode()).hexdigest()[:12], *DATED)


class WithList(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ids.txt")
        p = mock.patch.dict(os.environ, {"PDFOVERLAY_PRIVATE_IDS": self.path})
        p.start()
        self.addCleanup(p.stop)
        self.write("# a comment", "", *IDS)

    def write(self, *lines):
        with open(self.path, "w") as fh:
            fh.write("\n".join(lines) + "\n")


class PrivateIds(WithList):
    def test_doc_id_is_of_the_name_as_board_draw_makes_it(self):
        self.assertEqual(private.doc_id("2004.05631v1"), "2004.05631v1")
        self.assertEqual(private.doc_id("arxiv.2002.06055"), "arxiv.2002.06055")
        long = "Infineon-motorcontrol_handbook-v01"
        self.assertEqual(private.doc_id(long), "lib:" + hashlib.sha256(long.encode()).hexdigest()[:12],
                         "over 20 characters: the hash of the NAME")
        self.assertTrue(private.doc_id("no digits here").startswith("lib:"))

    def test_private_by_name(self):
        self.assertEqual(private.listed(), set(IDS))
        sha = IDS[0][4:]
        for n in (INVOICE, INVOICE + "-p0003", INVOICE + "-p0003-ours", *DATED, "x %s y" % DATED[1], DATED[0] + "-p0003", DATED[0] + "99",
                  "lib_%s-p0003" % sha, "lib_%s-p0003-ours" % sha, IDS[0]):
            self.assertTrue(private.is_private(n), n)
        for n in ("a/%s/b.pdf" % DATED[0], "lib_%s-p0003" % sha):
            self.assertTrue(private.holds_private(n), n)
        for n in ("arxiv.2002.06055", "scan-19990101-0102", "lib_9999b2a8b958-p0003", "2004.05631v1"):
            self.assertFalse(private.is_private(n), n)
            self.assertFalse(private.holds_private(n), n)

    def test_an_id_matches_a_short_name_with_a_digit_too(self):      # doc_id gives such a name as itself
        self.write("lib:" + hashlib.sha256(b"letter2").hexdigest()[:12])
        self.assertTrue(private.is_private("letter2"))

    def test_the_list_is_read_again_when_it_changes(self):
        self.assertFalse(private.is_private("another-name-1"))
        self.write("another-name-1", "and-one-more")
        self.assertTrue(private.is_private("another-name-1"))


class NoListNoWalk(WithList):
    """without a usable list nothing is walked"""

    def every_function_stops(self):
        lib = os.path.join(self.dir.name, "library")
        os.makedirs(os.path.join(lib, "arxiv.2002.06055"), exist_ok=True)
        for f in (lambda: private.library_names(lib), lambda: private.library_dirs(lib),
                  lambda: private.library_glob(lib, "*.json"), lambda: private.is_private("arxiv.2002.06055"),
                  lambda: private.holds_private("arxiv.2002.06055")):
            with self.assertRaises(private.ListMissing) as c:
                f()
            self.assertIn(self.path, str(c.exception))

    def test_no_file(self):
        os.remove(self.path)
        self.every_function_stops()

    def test_no_entry_or_a_wrong_one(self):
        for lines in (("",), ("# nothing yet",), ("lib:12",), ("none", "a-name")):
            self.write(*lines)
            self.every_function_stops()

    def test_an_empty_library_stops_too(self):
        os.remove(self.path)
        empty = os.path.join(self.dir.name, "empty")
        os.makedirs(empty)
        with self.assertRaises(private.ListMissing):
            private.library_dirs(empty)

    def test_none_is_a_list(self):
        self.write("none")
        self.assertEqual(private.listed(), frozenset())
        self.assertFalse(private.is_private(INVOICE))

    def test_the_usual_place_is_ignored_by_git(self):
        self.assertEqual(private.LIST, ROOT / "work" / "private-ids.txt")
        self.assertIn("work/", (ROOT / ".gitignore").read_text().split("\n"))


class NeverOpened(WithList):
    """a library with the invoice's folder in it: the walk lists the library and never lists, stats or opens the
    invoice's folder or anything under it"""

    def test_the_invoice_folder_is_never_opened(self):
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
            with mock.patch.object(builtins, "open", guard(builtins.open)), \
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
            # the other side: unguarded, the same walk does reach it
            self.write("none")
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
        try:
            private.listed()
        except private.ListMissing as e:
            self.skipTest("NOT RUN: %s" % e)
        for rel, _pages in test_lines2pdf.LIBRARY_PDFS:
            self.assertFalse(private.is_private(rel.split("/")[0]), rel)

    def test_the_guard_can_fail(self):
        src = 'L = "~/pdfdrill-library"\nfor d in L.iterdir(): pass\n'
        self.assertTrue(self.LIBRARY.search(src) and self.WALK.search(src))


if __name__ == "__main__":
    unittest.main()
