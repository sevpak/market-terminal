#!/usr/bin/env python3
"""Local-only helper: hashes the owner's admin-login password for
ADMIN_PASSWORD_HASH (required alongside the TOTP code). Run it yourself on
your own machine; the password is read without echo and never stored.

Usage: python scripts/generate_admin_password_hash.py
"""

import getpass
import sys

from werkzeug.security import generate_password_hash


def main() -> None:
    password = getpass.getpass("Admin password: ")
    if getpass.getpass("Repeat: ") != password:
        sys.exit("Passwords don't match.")
    if len(password) < 12:
        sys.exit("Use at least 12 characters.")
    # Single-quoted: the hash contains '$', which systemd's EnvironmentFile
    # would otherwise try to expand.
    print("\nAdd this line to the VM's .env, then restart market-terminal:\n")
    print(f"ADMIN_PASSWORD_HASH='{generate_password_hash(password)}'")


if __name__ == "__main__":
    main()
