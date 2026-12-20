"""deploy/backup: each upload kept once (backup.sh), listed by each night's
archive, put back by restore.sh and checked by restore-test.sh.

The scripts run for real (bash, GNU tar and find, as in the backup image);
PostgreSQL's commands are stand-ins, since only the files are tested here.
With the age tool, the lab's key locks everything, as on a server."""
from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "deploy" / "backup"


def _gnu() -> bool:
    try:
        tar = subprocess.run(["tar", "--version"], capture_output=True, text=True).stdout
        find = subprocess.run(["find", "--version"], capture_output=True, text=True).stdout
    except OSError:
        return False
    return "GNU tar" in tar and "GNU findutils" in find and all(map(shutil.which, ("bash", "sha256sum", "shuf", "comm")))


# psql answers 0 open connections and 1 for any count; the rest do nothing.
STAND_INS = {
    "psql": 'case "$*" in *pg_stat_activity*) echo 0 ;; *) echo 1 ;; esac',
    "pg_dump": 'for a in "$@"; do case "$a" in --file=*) printf "PGDMP stand-in" > "${a#--file=}" ;; esac; done',
    "pg_restore": "exit 0",
    "createdb": "exit 0",
    "dropdb": "exit 0",
}


@unittest.skipUnless(_gnu(), "needs bash, GNU tar and find (as in the backup image)")
class UploadsKeptOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        bin_ = self.tmp / "bin"
        bin_.mkdir()
        for name, body in STAND_INS.items():
            (bin_ / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
            (bin_ / name).chmod(0o755)
        self.backups, self.appdata, self.labkey = self.tmp / "backups", self.tmp / "appdata", self.tmp / "labkey"
        for d in (self.backups, self.appdata / "uploads" / "gels", self.labkey):
            d.mkdir(parents=True)
        self.locked = bool(shutil.which("age"))
        if self.locked:
            from pyrage import x25519
            ident = x25519.Identity.generate()
            (self.labkey / "lab.pub").write_text(str(ident.to_public()) + "\n")
            (self.labkey / "lab.key").write_text(str(ident) + "\n")
        (self.appdata / "signing.key").write_text("not an upload")
        self.files = {
            "20261201_aa_Xu_2024.pdf": os.urandom(5000),
            "gels/20261202_bb_gel.png": os.urandom(3000),
            "20261203_cc_odd [1]*.pdf": os.urandom(100),
        }
        for rel, data in self.files.items():
            (self.appdata / "uploads" / rel).write_bytes(data)
        self.env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "BACKUP_ROOT": str(self.backups),
                    "APPDATA_DIR": str(self.appdata), "LABKEY_DIR": str(self.labkey), "KEEP_LOCAL": "2",
                    "RESTIC_REPOSITORY": "", "HEALTHCHECK_PING_URL": "", "PGDATABASE": "biomanager"}

    def run_script(self, name, *args, ok=True, **env):
        r = subprocess.run(["bash", str(SCRIPTS / name), *args], env={**self.env, **env},
                           capture_output=True, text=True, timeout=120)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def backup(self):
        time.sleep(1.1)  # a backup is named by its second
        return self.run_script("backup.sh").stdout

    def stored(self):
        return sorted(p.name for p in (self.backups / "uploads").iterdir())

    def lists(self):
        return sorted((self.backups / "uploads-lists").iterdir())

    def newest(self, kind):
        return sorted((self.backups / kind).iterdir())[-1]

    def members(self, archive):
        if archive.suffix == ".age":
            opened = self.tmp / "opened.tar.gz"
            subprocess.run(["age", "-d", "-i", str(self.labkey / "lab.key"), "-o", str(opened), str(archive)], check=True)
            archive = opened
        with tarfile.open(archive) as t:
            return {m.name: (t.extractfile(m).read() if m.isfile() else None) for m in t.getmembers()}

    def test_each_upload_is_stored_once_and_the_archive_lists_it(self):
        out = self.backup()
        self.assertIn("3 uploads (3 new", out)
        stored = self.stored()
        self.assertEqual(len(stored), 3)
        self.assertTrue(all(n.endswith(".age") for n in stored) if self.locked else
                        all(len(n) == 64 for n in stored), stored)
        # The archive: no upload in it, the folder itself and the list of what is stored.
        members = self.members(self.newest("files"))
        self.assertIn("./signing.key", members)
        self.assertIn("./uploads", members)
        self.assertFalse([m for m in members if m.startswith("./uploads/") and members[m] is not None], members)
        listed = dict(line.split("\t")[::-1] for line in members["./.uploads-in-store"].decode().splitlines())
        self.assertEqual(sorted(listed), sorted(self.files))
        self.assertEqual(self.lists()[0].read_text().split(), sorted(listed.values()))
        # The next night stores nothing again.
        self.assertIn("3 uploads (0 new", self.backup())
        self.assertEqual(self.stored(), stored)
        self.assertEqual(len(self.lists()), 2)

    def test_a_stored_upload_goes_once_no_kept_backup_lists_it(self):
        self.backup()
        before = set(self.stored())
        (self.appdata / "uploads" / "gels/20261202_bb_gel.png").unlink()
        (self.appdata / "uploads" / "20261204_dd_new.pdf").write_bytes(b"%PDF new")
        self.backup()
        self.assertEqual(len(self.stored()), 4)       # the gel is still in the first backup
        self.backup()                                  # KEEP_LOCAL=2: the first backup goes, and the gel with it
        self.assertEqual(len(self.lists()), 2)
        self.assertEqual(len(set(self.stored()) & before), 2)
        self.assertEqual(len(self.stored()), 3)

    def test_restore_puts_the_uploads_back_and_the_restore_test_checks_them(self):
        self.backup()
        out = self.run_script("restore-test.sh").stdout
        self.assertIn("restore test passed", out)
        self.assertIn("3 uploads stored (3 opened and checked)", out)
        dump, files = self.newest("db"), self.newest("files")
        shutil.rmtree(self.appdata / "uploads")
        (self.appdata / "signing.key").unlink()
        out = self.run_script("restore.sh", str(dump), str(files)).stdout
        self.assertIn("3 uploads put back", out)
        for rel, data in self.files.items():
            self.assertEqual((self.appdata / "uploads" / rel).read_bytes(), data, rel)
        self.assertEqual((self.appdata / "signing.key").read_text(), "not an upload")
        self.assertFalse((self.appdata / ".uploads-in-store").exists())

    def test_a_missing_stored_upload_stops_the_restore_before_anything_changes(self):
        self.backup()
        elsewhere = self.tmp / "copied"
        shutil.copytree(self.backups / "uploads", elsewhere)
        (self.backups / "uploads" / self.stored()[0]).unlink()
        self.assertIn("RESTORE TEST FAILED", self.run_script("restore-test.sh", ok=False).stdout)
        dump, files = str(self.newest("db")), str(self.newest("files"))
        r = self.run_script("restore.sh", dump, files, ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("1 of the 3 uploads this backup lists are not in", r.stdout)
        self.assertIn("nothing was changed", r.stdout)
        self.assertFalse(list(self.appdata.glob(".before-restore-*")))
        # Told where a whole copy of them is, it takes them from there.
        self.assertIn("3 uploads put back", self.run_script("restore.sh", dump, files, UPLOADS_STORE=str(elsewhere)).stdout)
