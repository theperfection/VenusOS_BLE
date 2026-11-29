import base64
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from audit_publication import Audit, AuditError, run
import audit_publication as audit_policy


class PublicationAuditTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name)
        self.git("init", "-q", "--initial-branch=main")
        self.git("config", "user.name", "Synthetic Author")
        self.git("config", "user.email", "synthetic@example.invalid")
        (self.repo / "sample.txt").write_text("ordinary synthetic fixture\n")
        self.git("add", "sample.txt")
        self.git("commit", "-qm", "Synthetic baseline")

    def git(self, *arguments):
        return subprocess.check_output(["git", *arguments], cwd=self.repo, stderr=subprocess.PIPE)

    def test_private_representations_in_objects_and_annotated_tag(self):
        marker = b"SyntheticProtectedMarker-" + bytes(range(65, 69))
        hex_marker = marker.hex()
        encoded_marker = base64.urlsafe_b64encode(marker).decode().rstrip("=")
        self.git("config", "user.name", hex_marker)
        self.git("commit", "--allow-empty", "-qm", "Synthetic metadata")
        self.git("tag", "-a", "synthetic", "-m", encoded_marker)
        self.git("config", "user.name", "Synthetic Author")
        self.git("commit", "--allow-empty", "-qm", "Clean message")
        audit = Audit(self.repo, (marker,))
        audit.history(["refs/heads/main", "refs/tags/synthetic"])
        self.assertGreater(audit.object_count, 4)
        self.assertIn("dato riservato locale", audit.findings)
        self.assertIn("dato riservato locale in forma codificata", audit.findings)

    def test_bluetooth_key_bytes_inside_base64_container(self):
        fake_key_bytes = bytes(range(70, 86))
        audit = Audit(self.repo, (fake_key_bytes.hex().encode(),))
        audit.data(base64.b64encode(b"synthetic frame " + fake_key_bytes + b" end"))
        self.assertIn("dato riservato locale in forma codificata", audit.findings)

    def test_ignored_archive_and_renamed_bundle_are_inspected(self):
        (self.repo / ".gitignore").write_text("/artifact.payload\n")
        container = io.BytesIO()
        with zipfile.ZipFile(container, "w") as archive:
            archive.writestr("sample.txt", "synthetic")
        (self.repo / "artifact.payload").write_bytes(container.getvalue())
        self.git("check-ignore", "artifact.payload")
        (self.repo / "backup.data").write_bytes(base64.b64encode(b"# v" + b"2 git bundle\n"))
        audit = Audit(self.repo)
        audit.worktree()
        self.assertIn("archivio o bundle", audit.findings)
        self.assertIn(b"artifact.payload", audit.scanned_paths)
        self.assertIn(b"backup.data", audit.scanned_paths)
        encoded_bundle = Audit(self.repo)
        encoded_bundle.data((self.repo / "backup.data").read_bytes())
        self.assertIn("archivio o bundle", encoded_bundle.findings)

    def test_index_inspection_is_independent_of_worktree(self):
        fake_key = bytes(range(71, 87)).hex().encode()
        sample = self.repo / "sample.txt"
        sample.write_bytes(fake_key)
        self.git("add", "sample.txt")
        sample.write_text("ordinary synthetic fixture\n")
        audit = Audit(self.repo, (fake_key,))
        audit.staged()
        self.assertIn("dato riservato locale", audit.findings)

    def test_missing_ref_or_scanner_blocks_audit(self):
        with self.assertRaises(AuditError):
            run(self.repo, refs=["refs/heads/missing"])
        with self.assertRaises(OSError):
            run(self.repo, staged=True, executable=str(self.repo / "absent-scanner"))

    def test_historical_exception_cannot_hide_an_address_outside_that_commit(self):
        synthetic_address = b".".join(str(octet).encode() for octet in (10, 90, 80, 70))
        readme = self.repo / "README.md"
        readme.write_bytes(b"scp -r . root@" + synthetic_address + b":/data/victron-ble-dbus\n")
        self.git("add", "README.md")
        self.git("commit", "-qm", "Synthetic historical README")
        historical_commit = self.git("rev-parse", "HEAD").strip().decode()
        historical_blob = self.git("rev-parse", "HEAD:README.md").strip().decode()
        legacy_context = {historical_blob: (b"README.md", {historical_commit})}
        with patch.object(audit_policy, "LEGACY_SCP_ADDRESS", synthetic_address), patch.object(
            audit_policy, "LEGACY_README_CONTEXTS", legacy_context
        ):
            historical_audit = Audit(self.repo)
            historical_audit.history(["refs/heads/main"])
            self.assertFalse(historical_audit.findings)
            historical_audit.worktree()
            self.assertIn("IP fuori dagli esempi consentiti", historical_audit.findings)

            self.git("commit", "--allow-empty", "-qm", "Synthetic later reuse of the same blob")
            later_audit = Audit(self.repo)
            later_audit.history(["refs/heads/main"])
            self.assertIn("IP fuori dagli esempi consentiti", later_audit.findings)
