"""
    python manage_staff.py add nurse01            asks for the name and password
    python manage_staff.py list
    python manage_staff.py password nurse01       set a new password
    python manage_staff.py disable nurse01        signs them out and blocks sign-in
    python manage_staff.py enable nurse01
"""
import argparse
import getpass
import re
import sqlite3
import sys

import config
from nursecall import auth

ID_PATTERN = re.compile(r"^[a-z0-9._-]{3,40}$")
MIN_PASSWORD = 8


def ask_password():
    while True:
        first = getpass.getpass(f"Password (at least {MIN_PASSWORD} characters): ")
        if len(first) < MIN_PASSWORD:
            print(f"  Too short. Use at least {MIN_PASSWORD} characters.")
            continue
        if getpass.getpass("Type it again: ") != first:
            print("  The two passwords don't match. Try again.")
            continue
        return first


def main():
    parser = argparse.ArgumentParser(description="Manage nurse accounts for the Nurse Call dashboard.")
    parser.add_argument("--db", default=config.NURSECALL_DB, help="database file (default: the project's nursecall.db)")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="create an account")
    add.add_argument("staff_id")
    add.add_argument("--name", help="name shown on the dashboard")
    sub.add_parser("list", help="show all accounts")
    for name in ("password", "disable", "enable"):
        sub.add_parser(name).add_argument("staff_id")
    args = parser.parse_args()

    if args.command == "list":
        rows = auth.list_staff(args.db)
        if not rows:
            print("No staff accounts yet.  Create one:  python manage_staff.py add nurse01")
        for staff_id, name, active, created in rows:
            print(f"  {staff_id:<16} {name:<24} {'active' if active else 'disabled':<9} created {created}")
        return

    staff_id = auth.normalise_id(args.staff_id)
    if args.command == "add":
        if not ID_PATTERN.match(staff_id):
            sys.exit("Staff ID: 3-40 characters, letters, numbers, dots, dashes or underscores.")
        name = (args.name or input("Name shown on the dashboard (e.g. Aisha): ")).strip() or staff_id
        try:
            auth.add_staff(args.db, staff_id, name, ask_password())
        except sqlite3.IntegrityError:
            sys.exit(f"'{staff_id}' already exists. To change the password:  python manage_staff.py password {staff_id}")
        print(f"Created {staff_id} ({name}). They can now sign in to the nurse dashboard.")
    elif args.command == "password":
        print("Done." if auth.set_password(args.db, staff_id, ask_password()) else f"No account called '{staff_id}'.")
    else:
        ok = auth.set_active(args.db, staff_id, args.command == "enable")
        print(f"{staff_id} {args.command}d." if ok else f"No account called '{staff_id}'.")


if __name__ == "__main__":
    main()
