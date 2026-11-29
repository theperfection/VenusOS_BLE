"""Audit explicit publication refs, the Git index, and/or a local checkout."""

import argparse
import base64
import binascii
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


OID = re.compile(rb"[0-9a-f]{40}|[0-9a-f]{64}")
IPV4 = re.compile(rb"(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\w.])")
IPV6 = re.compile(rb"(?<![\w:])(?:[a-f0-9]{0,4}:){2,7}[a-f0-9]{0,4}(?![\w:])", re.I)
MAC = re.compile(rb"(?<![\w:])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![\w:])", re.I)
COMPACT_MAC = re.compile(rb"""(?im)^\s*(?:mac|mac_address|address)\s*[:=]\s*["']?([0-9a-f]{12})\b""")
SERIAL = re.compile(rb"(?<![\w])HQ[0-9]{4}[0-9A-Z]{5}(?![\w])")
KEY_ASSIGNMENT = re.compile(
    rb"""(?im)^\s*(?:advertisement[_ -]?key|aes[_ -]?key|bind[_ -]?key)\s*[:=]\s*["']?([0-9a-f]{32})\b"""
)
PERSONAL_PATH = re.compile(rb"(?i)(?:[a-z]:[/\\]users[/\\]|/home/|/users/)[\w.-]+")
GIT_LFS = b"version https://git-lfs.github.com/spec/v1"
ARCHIVE_EXTENSIONS = {
    ".zip", ".tar", ".tgz", ".gz", ".bz2", ".xz", ".7z", ".rar", ".bundle",
    ".whl", ".zst", ".cab", ".iso", ".tbz", ".tbz2", ".txz",
}
ARCHIVE_MAGIC = (
    b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"7z\xbc\xaf'\x1c",
    b"Rar!\x1a\x07", b"\x28\xb5\x2f\xfd", b"# v2 git bundle\n", b"# v3 git bundle\n",
)
PRIVATE_EXTENSIONS = {
    ".key", ".pem", ".p12", ".pfx", ".ppk", ".log", ".pcap", ".pcapng", ".btsnoop",
    ".pyc", ".pyo", ".sqlite", ".db", ".csv", ".xlsx",
}
PRIVATE_DIRECTORIES = {"captures", "logs", "reports", "private", "secrets", "local-security", ".venv", "__pycache__"}
DEMO_MACS = {
    b"aabbccddeeff", b"aabbccddee00", b"aabbccddee01", b"aabbccddee02",
    b"aabbccddee03", b"aabbccddee04", b"020000000001", b"020000000002",
    bytes(range(17, 103, 17)).hex().encode(),
}
DEMO_IPS = {ipaddress.ip_address(value) for value in ("192.168.1.10", "192.168.1.12")}
DEMO_NETWORKS = [ipaddress.ip_network(value) for value in (
    "127.0.0.0/8", "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32",
)]
DEMO_AES_KEYS = {alphabet * 2 for alphabet in (b"0123456789abcdef", b"fedcba9876543210")}
ENCODED_TOKEN = re.compile(rb"(?<![0-9A-Za-z+/_-])[0-9A-Za-z+/_-]{8,}={0,2}(?![0-9A-Za-z+/_=-])")
READABLE_FRAGMENT = re.compile(rb"[\t\r\n -~]{8,}")

# Due sole copie storiche del Quick Start upstream, verificate e autorizzate.
LEGACY_SCP_ADDRESS = str(ipaddress.IPv4Address(bytes((192, 168, 1, 169)))).encode()
LEGACY_README_CONTEXTS = {
    "2a31a26b688425c841eb8b2f374b9ac1c5236675": (b"VenusOS-BLE/README.md", {
        "3a3933cee6cc63eb01898b6c1bbfc8ce291469f2",
        "9169822361d9d72960215e08a9e70f89f9c44406",
        "4efbaeb07ee98596b7b9c2f2ea62d3316bf97336",
        "ca8a911b909bb6d8c27908b38735cd9eda803366",
    }),
    "7dc895fa26d1fc4e665349a2dc228b4ed6cd0842": (b"README.md", {
        "9d33f442426a1e993eca61ad37c6638f48bb8581",
        "1e6c175376c0cb62531bc64647eec89a34d3caa8",
        "5831928f028400bb738d1d61cb9999c2a50e4964",
        "67dd5f88937321bfd0c8aa619c7ab35a90876bdc",
        "921d6eaf982422e0cac2a84502a783b15afa1417",
    }),
}


class AuditError(Exception):
    pass


def git(root, *arguments, input_data=None):
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    result = subprocess.run(
        ["git", *arguments], cwd=root, env=env, input=input_data, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=False,
    )
    if result.returncode != 0:
        raise AuditError(f"Comando Git non riuscito ({arguments[0]})")
    return result.stdout


def checked_oid(value):
    if not OID.fullmatch(value):
        raise AuditError("Identificativo Git non valido")
    return value.decode("ascii")


def assert_complete_checkout(root):
    if git(root, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise AuditError("Clone shallow: la cronologia non è interamente disponibile")


def read_objects(root, object_ids):
    payload = git(root, "cat-file", "--batch", input_data=b"\n".join(object_ids) + b"\n")
    offset = 0
    for expected_id in object_ids:
        end_header = payload.index(b"\n", offset)
        object_id, object_type, length = payload[offset:end_header].split()
        if object_id != expected_id or object_type not in {b"blob", b"tree", b"commit", b"tag"}:
            raise AuditError("Tipo o identificativo dell'oggetto Git inatteso")
        start = end_header + 1
        end = start + int(length)
        if payload[end:end + 1] != b"\n":
            raise AuditError("Oggetto Git incompleto")
        yield checked_oid(object_id), object_type, payload[start:end]
        offset = end + 1
    if offset != len(payload):
        raise AuditError("Risposta inattesa durante la lettura degli oggetti Git")


def path_reasons(path):
    normalized = PurePosixPath(path.lower().replace("\\", "/"))
    name = normalized.name
    if normalized.suffix in ARCHIVE_EXTENSIONS:
        return {"archivio o bundle"}
    if normalized.suffix in PRIVATE_EXTENSIONS or PRIVATE_DIRECTORIES.intersection(normalized.parts):
        return {"artefatto locale o file di credenziali"}
    if name == ".env" or name.startswith((".env.", "config.local.")) or name in {
        "id_rsa", "id_ed25519", "id_ecdsa", "known_hosts", "authorized_keys",
    }:
        return {"configurazione privata"}
    if name.startswith("config") and name.endswith(".toml") and not (
        "examples" in normalized.parts and name in {"config.example.toml", "config.venus.example.toml"}
    ):
        return {"configurazione operativa"}
    return set()


def content_reasons(data):
    reasons = set()
    if data.startswith(ARCHIVE_MAGIC) or data[257:262] == b"ustar":
        reasons.add("archivio o bundle")
    if data.startswith(GIT_LFS):
        reasons.add("oggetto LFS esterno")
    if PERSONAL_PATH.search(data):
        reasons.add("percorso personale")
    macs = MAC.findall(data) + COMPACT_MAC.findall(data)
    if any(address.lower().replace(b":", b"").replace(b"-", b"") not in DEMO_MACS for address in macs):
        reasons.add("MAC fuori dagli esempi consentiti")
    if SERIAL.search(data):
        reasons.add("numero di serie Victron")
    for candidate in IPV4.findall(data) + IPV6.findall(data):
        try:
            address = ipaddress.ip_address(candidate.decode("ascii"))
        except ValueError:
            continue
        if address not in DEMO_IPS and not address.is_unspecified and not address.is_loopback and not any(
            address in network for network in DEMO_NETWORKS
        ):
            reasons.add("IP fuori dagli esempi consentiti")
    if any(key.lower() not in DEMO_AES_KEYS for key in KEY_ASSIGNMENT.findall(data)):
        reasons.add("chiave esadecimale in configurazione")
    return reasons


def decoded_candidates(data):
    """Decode common portable forms without executing the inspected data."""
    for match in ENCODED_TOKEN.finditer(data):
        token = match.group()
        if len(token) % 2 == 0 and re.fullmatch(rb"[0-9a-fA-F]+", token):
            yield binascii.unhexlify(token)
        if len(token) % 4 == 1:
            continue
        try:
            decoded = base64.b64decode(token + b"=" * (-len(token) % 4), altchars=b"-_", validate=True)
        except binascii.Error:
            continue
        if decoded:
            yield decoded


def protected_variants(values):
    variants = set()
    for value in values:
        for spelling in {value, value.lower(), value.upper()}:
            variations = {spelling}
            for encoding in ("utf-16-le", "utf-16-be"):
                variations.add(spelling.decode("utf-8").encode(encoding))
            if re.fullmatch(rb"[0-9a-fA-F]{32}", spelling):
                variations.add(binascii.unhexlify(spelling))
            variants.update(variations)
            for variant in variations:
                variants.add(variant.hex().encode())
                variants.add(base64.b64encode(variant).rstrip(b"="))
                variants.add(base64.urlsafe_b64encode(variant).rstrip(b"="))
    return variants


class Audit:
    def __init__(self, root, protected=()):
        self.root = root
        self.protected = protected_variants(protected)
        self.folded_protected = {value.lower() for value in protected}
        self.findings = set()
        self.gitleaks_input = []
        self.scanned_data = set()
        self.scanned_paths = set()
        self.object_count = 0

    def is_protected(self, data):
        if not self.protected:
            return False
        folded = data.lower()
        return any(value in data for value in self.protected) or any(
            value in folded for value in self.folded_protected
        )

    def path(self, path):
        if path in self.scanned_paths:
            return
        self.scanned_paths.add(path)
        try:
            decoded_path = path.decode("utf-8")
        except UnicodeDecodeError as error:
            raise AuditError("Percorso Git non UTF-8") from error
        self.findings.update(path_reasons(decoded_path))
        self.data(path)

    def data(self, data):
        if data in self.scanned_data:
            return
        self.scanned_data.add(data)
        self.findings.update(content_reasons(data))
        if self.is_protected(data):
            self.findings.add("dato riservato locale")
        scan_text = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", b"\n", data)
        self.gitleaks_input.append(scan_text.decode("utf-8", errors="replace").encode())
        for decoded in decoded_candidates(data):
            if self.is_protected(decoded):
                self.findings.add("dato riservato locale in forma codificata")
            self.findings.update(content_reasons(decoded))
            self.gitleaks_input.extend(READABLE_FRAGMENT.findall(decoded))

    def history(self, refs):
        assert_complete_checkout(self.root)
        qualified = []
        for ref in refs:
            if not (ref.startswith("refs/heads/") or ref.startswith("refs/tags/") or OID.fullmatch(ref.encode())):
                raise AuditError("Specificare ref completi o identificativi Git")
            qualified.append(git(self.root, "rev-parse", "--verify", ref).strip())
        for object_id in qualified:
            checked_oid(object_id)
        git(self.root, "fsck", "--strict", "--no-reflogs", "--no-dangling",
            *(object_id.decode() for object_id in qualified))
        objects = set(git(self.root, "rev-list", "--objects", "--no-object-names", "--stdin",
                          input_data=b"\n".join(qualified) + b"\n").splitlines()).union(qualified)
        trees = {}
        direct_targets = set(qualified)
        records = list(read_objects(self.root, sorted(objects)))
        for object_name, object_type, data in records:
            if object_type == b"commit":
                tree = checked_oid(data.split(b"\n", 1)[0].removeprefix(b"tree "))
                trees.setdefault(tree, set()).add(object_name)
            elif object_type == b"tree" and object_name.encode() in qualified:
                trees.setdefault(object_name, set())
            elif object_type == b"tag":
                target, kind, *_ = data.split(b"\n", 3)
                destination = target.removeprefix(b"object ")
                direct_targets.add(destination)
                if kind == b"type tree":
                    trees.setdefault(checked_oid(destination), set())
        allowed_blobs = set()
        rejected_blobs = set()
        for tree, commits in trees.items():
            for item in git(self.root, "ls-tree", "-r", "-z", tree).split(b"\0"):
                if not item:
                    continue
                metadata, path = item.split(b"\t", 1)
                mode, object_type, object_id = metadata.split()
                if mode in (b"120000", b"160000") or object_type != b"blob":
                    self.findings.add("link simbolico o contenuto Git esterno")
                self.path(path)
                blob = checked_oid(object_id)
                if blob in LEGACY_README_CONTEXTS:
                    allowed_path, allowed_commits = LEGACY_README_CONTEXTS[blob]
                    if (path != allowed_path or not commits or not commits.issubset(allowed_commits)
                            or tree.encode() in direct_targets or object_id in direct_targets):
                        rejected_blobs.add(blob)
                    else:
                        allowed_blobs.add(blob)
        for object_name, object_type, data in records:
            if object_type == b"blob" and object_name in allowed_blobs - rejected_blobs:
                if self.is_protected(data):
                    self.findings.add("dato riservato locale")
                command = b"scp -r . root@" + LEGACY_SCP_ADDRESS + b":/data/victron-ble-dbus"
                if command not in data.splitlines() or data.count(LEGACY_SCP_ADDRESS) != 1:
                    raise AuditError("Occorrenza storica del Quick Start diversa da quella autorizzata")
                data = data.replace(command, command.replace(LEGACY_SCP_ADDRESS, b"venus.local"), 1)
            self.data(data)
        self.object_count = len(objects)

    def staged(self):
        for item in git(self.root, "ls-files", "--stage", "-z").split(b"\0"):
            if not item:
                continue
            metadata, path = item.split(b"\t", 1)
            mode, object_id, stage = metadata.split()
            if stage != b"0":
                raise AuditError("Index Git con conflitti")
            if mode in (b"120000", b"160000"):
                self.findings.add("link simbolico o contenuto Git esterno")
                continue
            self.path(path)
            self.data(git(self.root, "cat-file", "blob", checked_oid(object_id)))

    def worktree(self):
        for folder, directories, files in os.walk(self.root, onerror=self.walk_error):
            current = Path(folder)
            if current == self.root:
                directories[:] = [entry for entry in directories if entry.casefold() != ".git"]
                files = [entry for entry in files if entry.casefold() != ".git"]
            for name in directories + files:
                path = current / name
                self.path(path.relative_to(self.root).as_posix().encode())
                if path.is_symlink() or path.is_junction():
                    raise AuditError("Link nel checkout: destinazione fuori dall'audit")
                if path.is_file():
                    self.data(path.read_bytes())

    @staticmethod
    def walk_error(error):
        raise AuditError("File del checkout non leggibile") from error

    def gitleaks(self, executable):
        policy = Path(__file__).with_name("gitleaks.toml")
        if not policy.is_file():
            raise AuditError("Configurazione Gitleaks mancante")
        result = subprocess.run(
            [executable, "stdin", "--config", str(policy), "--redact=100", "--no-banner",
             "--no-color", "--exit-code=17", "--report-format=json", "--report-path=-",
             "--ignore-gitleaks-allow"],
            input=b"\n\n".join(self.gitleaks_input), cwd=self.root,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
        if result.returncode == 17:
            rules = {entry["RuleID"] for entry in json.loads(result.stdout)}
            if not rules or any(not re.fullmatch(r"[a-zA-Z0-9_-]+", rule) for rule in rules):
                raise AuditError("Risultato Gitleaks non verificabile")
            self.findings.add("Gitleaks (" + ", ".join(sorted(rules)) + ")")
        elif result.returncode:
            raise AuditError("Gitleaks non ha completato la scansione")


def run(root, *, refs=(), staged=False, worktree=False, protected=(), executable="gitleaks"):
    if not (refs or staged or worktree):
        raise AuditError("Nessun ambito di audit")
    audit = Audit(root, protected)
    if refs:
        audit.history(refs)
    if staged:
        audit.staged()
    if worktree:
        audit.worktree()
    audit.gitleaks(executable)
    if audit.findings:
        raise AuditError("Dati o artefatti non pubblicabili: " + ", ".join(sorted(audit.findings)))
    return audit.object_count, len(audit.scanned_data), len(audit.scanned_paths)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--ref", action="append", default=[])
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--worktree", action="store_true")
    parser.add_argument("--gitleaks", default="gitleaks")
    args = parser.parse_args()
    try:
        counts = run(args.repo.resolve(), refs=args.ref, staged=args.staged, worktree=args.worktree,
                     executable=args.gitleaks)
    except AuditError as error:
        print(f"Audit bloccato. {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Audit bloccato. Controllare ambito, integrità degli oggetti e disponibilità di Gitleaks.", file=sys.stderr)
        return 1
    print(f"Audit superato. Oggetti Git: {counts[0]}, contenuti: {counts[1]}, percorsi: {counts[2]}.")
    return 0


if __name__ == "__main__":
    sys.exit(cli())
