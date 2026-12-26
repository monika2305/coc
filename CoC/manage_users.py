"""Create and manage GlassBox accounts from the server's command line.

    python manage_users.py add you@example.com "Your Name" --role admin
    python manage_users.py role you@example.com reviewer
    python manage_users.py password you@example.com
    python manage_users.py suspend you@example.com
    python manage_users.py restore you@example.com
    python manage_users.py list
    python manage_users.py reload-demo

Roles: admin runs the workspace; recruiter hires; reviewer checks decisions and
answers candidates; compliance alone reads protected declarations.

Creating the first account turns sign-in on for the whole HR workspace.

There is no public sign-up. Passwords are typed at a hidden prompt, never passed
as an argument, so they do not end up in shell history.
"""
import argparse
import getpass
import re
import sqlite3
import sys

import access
import actors
import api
import passwords
import repositories

ROLES = tuple(access.ROLES)


def ask_password():
    first = getpass.getpass("Password (at least %d characters): " % passwords.MIN_LENGTH)
    if first != getpass.getpass("Repeat password: "):
        sys.exit("The passwords do not match. Nothing was changed.")
    try:
        return passwords.hash_password(first)
    except ValueError as error:
        sys.exit("%s Nothing was changed." % error)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manage GlassBox accounts.")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("add")
    add.add_argument("email")
    add.add_argument("name")
    add.add_argument("--role", choices=ROLES, default="recruiter")
    role = commands.add_parser("role")
    role.add_argument("email")
    role.add_argument("role", choices=ROLES)
    for name in ("password", "suspend", "restore"):
        commands.add_parser(name).add_argument("email")
    commands.add_parser("list")
    commands.add_parser("reload-demo", help="replace everything in the demo workspace with the sample data")
    args = parser.parse_args(argv)

    if args.command == "reload-demo":
        api.load_full_demo()
        print("Done. The demo workspace holds only the sample data.")
        return

    ctx = repositories.default_org_context()
    conn = api.get_conn()
    try:
        members = repositories.accounts.list_members(conn, ctx)
        if args.command == "list":
            for m in members:
                print("%-32s %-24s %-11s %s" % (m["email"], m["display_name"], m["role"], m["status"]))
            print("%d account(s)" % len(members))
            return

        email = args.email.strip()
        if args.command == "add":
            name = actors.clean_name(args.name)
            if not re.fullmatch(r"[^@\s()]+@[^@\s()]+\.[^@\s()]+", email) or not name:
                sys.exit("Enter a valid email address and a name.")
            try:
                user_id = repositories.accounts.add_member(conn, ctx, email, name, args.role, ask_password())
            except sqlite3.IntegrityError:
                sys.exit("An account with that email already exists.")
            event = "ACCOUNT_CREATED"
        else:
            user_id = next((m["id"] for m in members if m["email"].lower() == email.lower()), None)
            if not user_id:
                sys.exit("No account with that email.")
            if args.command == "password":
                repositories.accounts.set_password(conn, ctx, user_id, ask_password())
                event = "PASSWORD_CHANGED"
            elif args.command == "role":
                repositories.accounts.set_role(conn, ctx, user_id, args.role)
                event = "ROLE_CHANGED"
            else:
                status = "suspended" if args.command == "suspend" else "active"
                repositories.accounts.set_member_status(conn, ctx, user_id, status)
                event = "ACCOUNT_SUSPENDED" if status == "suspended" else "ACCOUNT_RESTORED"
        detail = {"role": args.role} if args.command in ("add", "role") else None
        repositories.ledger.append(conn, ctx, event, user_id, detail=detail)
        conn.commit()
        print("Done.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
