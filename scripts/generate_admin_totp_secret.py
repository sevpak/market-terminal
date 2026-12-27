#!/usr/bin/env python3
"""One-time, local-only helper: generates a TOTP secret for the owner-only
admin-login bypass (see
the internal design notes). Never
imported by the deployed app -- run this by hand on your own machine, not
on the VM, and never commit its output anywhere.

Usage: python scripts/generate_admin_totp_secret.py
"""

import pyotp

ISSUER = "market-terminal"
ACCOUNT_NAME = "owner"


def main() -> None:
    secret = pyotp.random_base32()
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=ACCOUNT_NAME, issuer_name=ISSUER)

    print("Admin TOTP secret generated.\n")
    print(f"  Secret (base32):  {secret}")
    print(f"  Provisioning URI: {uri}\n")
    print("Next steps:")
    print("  1. In Apple Passwords (or any TOTP app), add a new verification")
    print("     code entry via 'Enter Setup Key' and paste the secret above")
    print(f"     (issuer: {ISSUER}, account: {ACCOUNT_NAME}).")
    print("  2. On the VM, add this line to .env:")
    print(f"       ADMIN_TOTP_SECRET={secret}")
    print("  3. Restart the tracker service so it picks up the new value.")
    print("\nThis secret is not saved anywhere by this script -- copy it now.")


if __name__ == "__main__":
    main()
