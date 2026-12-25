"""Heuristic local Git-history credential scan. Never prints matched secret values."""
import re
import subprocess
import sys

PATTERNS = {
    "Groq API key": rb"\bgsk_[A-Za-z0-9]{30,}\b",
    "OpenAI-style API key": rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{30,}\b",
    "GitHub token": rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b",
    "AWS access key": rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    "Neon password": rb"\bnpg_[A-Za-z0-9_-]{10,}\b",
    "private PEM key": rb"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----",
    "literal provider key assignment": rb"(?im)^\s*(?:export\s+)?(?:GROQ_API_KEY|SARVAM_API_KEY|OPENAI_API_KEY)\s*=\s*[\"']?[A-Za-z0-9_-]{20,}[\"']?\s*$",
    "literal PostgreSQL password": rb"postgres(?:ql)?://[^\s:/\"'<>]+:(?!PASSWORD@|password@|test@)[^\s@/\"'<>]+@[^\s/\"'<>]+",
}
COMPILED = {name: re.compile(pattern) for name, pattern in PATTERNS.items()}


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def sensitive_path(path):
    leaf = path.rsplit("/", 1)[-1].lower()
    return (leaf == ".env" or (leaf.startswith(".env.") and leaf not in {".env.example", ".env.sample", ".env.template"})
            or leaf.endswith((".pem", ".key", ".p12", ".sqlite", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm"))
            or leaf in {"credentials.json", "id_rsa", "id_ed25519"})


def main():
    commits = git("rev-list", "--all").decode().splitlines()
    inspected = set()
    findings = set()
    for commit in commits:
        for entry in git("ls-tree", "-r", "-z", commit).split(b"\0"):
            if not entry:
                continue
            meta, path_bytes = entry.split(b"\t", 1)
            _, kind, oid = meta.decode().split()
            path = path_bytes.decode("utf-8", errors="replace")
            if kind != "blob":
                continue
            if sensitive_path(path):
                findings.add((path, "sensitive filename in history"))
            if oid in inspected:
                continue
            inspected.add(oid)
            data = git("cat-file", "blob", oid)
            for name, pattern in COMPILED.items():
                if pattern.search(data):
                    findings.add((path, name))
    if findings:
        for path, reason in sorted(findings):
            # Escape filenames so a malicious path cannot inject terminal control sequences.
            print(f"REVIEW: {path!r} — {reason}")
    print(f"Scanned {len(commits)} commits and {len(inspected)} distinct blobs.")
    print(f"{len(findings)} potential findings. Heuristic only; never treats a clean scan as proof.")
    return 1 if findings else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (subprocess.CalledProcessError, OSError):
        sys.exit("Scan failed: run from the Git repository with Git installed.")
