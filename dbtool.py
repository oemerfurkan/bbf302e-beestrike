#!/usr/bin/env python3
"""Apply ordered SQL files to a PostgreSQL database using the psql command.

Subcommands
-----------
  reset   Execute RESET.sql from the SQL directory.
  apply   Apply every NN-name.sql file (sorted by name), except RESET.sql.

File name syntax
----------------
  <two digit decimal>-<name>.sql      e.g. 00-initial.sql, 01-user-roles.sql

Configuration (highest priority first)
--------------------------------------
  Database URL : --database-url  >  DATABASE_URL env var  >  DATABASE_URL in .env
  SQL directory: --sql-dir       >  SQL_DIR env var       >  SQL_DIR in .env

.env loading uses python-dotenv when installed, otherwise a small built-in
parser. Real environment variables are never overridden by the .env file.

Examples
--------
  ./dbsql.py apply
  ./dbsql.py --sql-dir ./db --database-url postgresql://u:p@localhost/app apply
  ./dbsql.py reset && ./dbsql.py apply
  ./dbsql.py --dry-run apply
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

RESET_FILE = "RESET.sql"
FILE_RE = re.compile(r"^(\d{2})-(.+)\.sql$")


# --------------------------------------------------------------------------- #
# Environment / .env handling
# --------------------------------------------------------------------------- #
def _parse_dotenv(path: Path) -> dict[str, str]:
    """Minimal .env parser (KEY=VALUE, optional 'export', quotes, # comments)."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if value and value[0] in "'\"":
            quote = value[0]
            end = value.find(quote, 1)
            value = value[1:end] if end != -1 else value[1:]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[key.strip()] = value
    return values


def load_dotenv_file(path: Path) -> None:
    """Load a .env file into os.environ without overriding existing variables."""
    if not path.is_file():
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(path, override=False)
    except ImportError:
        for key, value in _parse_dotenv(path).items():
            os.environ.setdefault(key, value)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def mask_url(url: str) -> str:
    """Hide the password in a database URL for logging."""
    try:
        parts = urlsplit(url)
        if parts.password:
            netloc = parts.netloc.replace(f":{parts.password}@", ":***@", 1)
            return urlunsplit(parts._replace(netloc=netloc))
    except ValueError:
        pass
    return url


def die(message: str, code: int = 1) -> "None":
    print(f"error: {message}", file=sys.stderr)
    sys.exit(code)


def collect_apply_files(sql_dir: Path) -> list[Path]:
    """Return NN-name.sql files sorted by name; RESET.sql is excluded."""
    files: list[Path] = []
    seen: dict[str, Path] = {}

    for path in sorted(sql_dir.iterdir()):
        if not path.is_file() or path.name == RESET_FILE:
            continue
        match = FILE_RE.match(path.name)
        if not match:
            if path.suffix.lower() == ".sql":
                print(
                    f"warning: skipping {path.name} (does not match NN-name.sql)",
                    file=sys.stderr,
                )
            continue
        number = match.group(1)
        if number in seen:
            die(
                f"duplicate sequence number {number}: "
                f"{seen[number].name} and {path.name}"
            )
        seen[number] = path
        files.append(path)

    return files


def run_psql(
    db_url: str, sql_file: Path, *, single_transaction: bool, dry_run: bool
) -> None:
    cmd = [
        "psql",
        "--dbname",
        db_url,
        "--no-psqlrc",
        "--quiet",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    if single_transaction:
        cmd.append("--single-transaction")
    cmd += ["--file", str(sql_file)]

    shown = [mask_url(c) if c == db_url else c for c in cmd]
    print(f"-> {sql_file.name}")
    if dry_run:
        print("   $ " + " ".join(shown))
        return

    result = subprocess.run(cmd)
    if result.returncode != 0:
        die(
            f"psql failed on {sql_file.name} (exit code {result.returncode})",
            result.returncode,
        )


# --------------------------------------------------------------------------- #
# Subcommands
# --------------------------------------------------------------------------- #
def cmd_reset(args: argparse.Namespace, db_url: str, sql_dir: Path) -> None:
    reset_path = sql_dir / RESET_FILE
    if not reset_path.is_file():
        die(f"{RESET_FILE} not found in {sql_dir}")
    run_psql(
        db_url,
        reset_path,
        single_transaction=args.single_transaction,
        dry_run=args.dry_run,
    )
    print("reset complete")


def cmd_apply(args: argparse.Namespace, db_url: str, sql_dir: Path) -> None:
    files = collect_apply_files(sql_dir)
    if not files:
        print(f"no SQL files to apply in {sql_dir}")
        return
    for path in files:
        run_psql(
            db_url,
            path,
            single_transaction=args.single_transaction,
            dry_run=args.dry_run,
        )
    print(f"applied {len(files)} file(s)")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apply ordered SQL files to a PostgreSQL database via psql.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="File names must look like NN-name.sql (e.g. 00-initial.sql). "
        f"{RESET_FILE} is only run by the 'reset' subcommand.",
    )
    parser.add_argument(
        "-d",
        "--database-url",
        metavar="URL",
        help="database URL (default: $DATABASE_URL)",
    )
    parser.add_argument(
        "-s",
        "--sql-dir",
        metavar="DIR",
        help="directory with SQL files (default: $SQL_DIR)",
    )
    parser.add_argument(
        "--env-file",
        default=".env",
        metavar="PATH",
        help="dotenv file to load (default: .env)",
    )
    parser.add_argument(
        "-1",
        "--single-transaction",
        action="store_true",
        help="run each file in a single transaction",
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="print the psql commands without running them",
    )

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("reset", help=f"execute {RESET_FILE}").set_defaults(func=cmd_reset)
    sub.add_parser(
        "apply", help=f"apply all NN-name.sql files except {RESET_FILE}"
    ).set_defaults(func=cmd_apply)
    return parser


def main() -> None:
    args = build_parser().parse_args()

    load_dotenv_file(Path(args.env_file))

    db_url = args.database_url or os.environ.get("DATABASE_URL")
    if not db_url:
        die("no database URL: use --database-url or set DATABASE_URL (env or .env)")

    sql_dir_value = args.sql_dir or os.environ.get("SQL_DIR")
    if not sql_dir_value:
        die("no SQL directory: use --sql-dir or set SQL_DIR (env or .env)")
    sql_dir = Path(sql_dir_value).expanduser()
    if not sql_dir.is_dir():
        die(f"SQL directory does not exist: {sql_dir}")

    if not args.dry_run and shutil.which("psql") is None:
        die("psql command not found in PATH")

    print(f"database: {mask_url(db_url)}")
    print(f"sql dir : {sql_dir}")
    args.func(args, db_url, sql_dir)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
