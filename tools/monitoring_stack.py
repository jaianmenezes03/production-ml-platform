"""Start the monitoring services, with local passwords that stay out of Git."""

import hashlib
import json
import secrets
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / ".secrets"
SERVICES = ("postgres", "clickhouse", "prometheus")
# The ones that enter with a password. What each one may do is in the settings and the migrations.
USERS = {
    "clickhouse": ("migrations", "ingestion", "monitoring"),
    "postgres": ("migrations", "monitoring", "approver"),
}
ROLES = ROOT / "configs" / "postgres" / "roles.sql"
Passwords = dict[str, dict[str, str]]


class MonitoringError(Exception):
    """The services could not be started."""


def read_passwords(folder: Path = FOLDER) -> Passwords:
    found: Passwords = json.loads((folder / "passwords.json").read_text(encoding="utf-8"))
    return found


def write_passwords(folder: Path = FOLDER) -> Passwords:
    """Keep the passwords that exist and create the ones that are missing."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "passwords.json"
    kept = read_passwords(folder) if path.exists() else {}
    passwords = {
        store: {user: kept.get(store, {}).get(user) or secrets.token_hex(32) for user in users}
        for store, users in USERS.items()
    }
    if passwords != kept:
        new = folder / "passwords.json.new"
        new.touch(mode=0o600)
        new.write_text(json.dumps(passwords, indent=2) + "\n", encoding="utf-8")
        new.replace(path)
    write_hashes(folder / "clickhouse-users.xml", passwords["clickhouse"])
    return passwords


def write_hashes(path: Path, passwords: dict[str, str]) -> None:
    lines = [
        f"  <{user}>{hashlib.sha256(password.encode()).hexdigest()}</{user}>\n"
        for user, password in passwords.items()
    ]
    text = "".join(["<clickhouse>\n", *lines, "</clickhouse>\n"])
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        # The container sees this same file, and would not see another one in its place.
        path.write_text(text, encoding="utf-8")
        # ClickHouse runs as another user of the machine. The folder is closed to everyone else.
        path.chmod(0o644)


def roles_script(passwords: dict[str, str]) -> str:
    variables = [f"\\set {user} '{password}'\n" for user, password in passwords.items()]
    return "".join(variables) + ROLES.read_text(encoding="utf-8")


def run(command: Sequence[str], text: str | None = None) -> None:
    result = subprocess.run(command, cwd=ROOT, input=text, encoding="utf-8", check=False)
    if result.returncode:
        raise MonitoringError(f"'{' '.join(command)}' failed with {result.returncode}")


def start(compose: Sequence[str] = ("docker", "compose"), folder: Path = FOLDER) -> None:
    passwords = write_passwords(folder)
    run([*compose, "up", "--wait", "--wait-timeout", "180", *SERVICES])
    # The passwords go by the standard input, because the arguments of a process are visible.
    psql = ["exec", "-T", "postgres", "psql", "-qX", "-v", "ON_ERROR_STOP=1", "-o", "/dev/null"]
    run([*compose, *psql], roles_script(passwords["postgres"]))


def main() -> int:
    try:
        start()
    except MonitoringError as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"Healthy: {', '.join(SERVICES)}. The passwords are in {FOLDER}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
