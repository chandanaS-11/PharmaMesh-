"""Create, update, reset, or inspect store login accounts (developer/admin recovery CLI).

Examples:
  python -m scripts.manage_accounts list
  python -m scripts.manage_accounts set --store-id 1 --username store1 --email central@example.com
  python -m scripts.manage_accounts reset-temp --store-id 1
  python -m scripts.manage_accounts init
"""
import argparse
import getpass
import sys

from sqlalchemy import select

from app.config import frontend_url, is_production
from app.database import SessionLocal, ensure_schema
from app.models import Store, StoreAccount
from app.services.auth import (
    create_local_claim_token,
    generate_temp_password,
    init_store_accounts,
    upsert_store_account,
)


def main():
    ap = argparse.ArgumentParser(description="Manage PharmaMesh+ store login accounts.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List all stores and account status (passwords are never shown).")
    sub.add_parser("init", help="Initialize any missing store accounts idempotently.")
    sub.add_parser("init-from-env", help="Alias for init (initialize missing store accounts).")

    p_set = sub.add_parser("set", help="Create or update username, email, and password for a store.")
    p_set.add_argument("--store-id", type=int, required=True)
    p_set.add_argument("--username", required=True)
    p_set.add_argument("--email", default=None)
    p_set.add_argument("--password", default=None, help="Omit to enter password securely via prompt.")
    p_set.add_argument("--email-verified", action="store_true", help="Mark this store's unique email as verified.")
    p_set.add_argument("--require-change", action="store_true", help="Require password change on next login.")

    p_temp = sub.add_parser("reset-temp", help="Generate a new temporary password for a store (admin recovery).")
    p_temp.add_argument("--store-id", type=int, required=True)

    p_onboard = sub.add_parser(
        "onboard",
        help="LOCAL DEV ONLY: Provision a store's owner email and print a single-use expiring claim token.",
    )
    p_onboard.add_argument("--store-id", type=int, required=True)
    p_onboard.add_argument("--email", required=True, help="Legitimate owner email address for this store.")

    args = ap.parse_args()
    if args.cmd == "onboard" and is_production():
        print("Error: local onboarding bootstrap is disabled in production (PHARMAMESH_ENV=production).", file=sys.stderr)
        sys.exit(1)

    ensure_schema()
    with SessionLocal() as db:
        if args.cmd == "list":
            accounts = {a.store_id: a for a in db.scalars(select(StoreAccount)).all()}
            for s in db.scalars(select(Store).order_by(Store.id)).all():
                acc = accounts.get(s.id)
                if acc:
                    flags = []
                    if acc.must_change_password:
                        flags.append("must_change_password")
                    if acc.email_verified:
                        flags.append("email_verified")
                    flag_str = f" [{', '.join(flags)}]" if flags else ""
                    print(f"Store {s.id}: {s.name} -> username={acc.username}, email={acc.email}{flag_str}")
                else:
                    print(f"Store {s.id}: {s.name} -> NO ACCOUNT")
        elif args.cmd in ("init", "init-from-env"):
            res = init_store_accounts(db)
            print(f"Initialized {res['created']} missing store account(s).")
        elif args.cmd == "set":
            pw = args.password or getpass.getpass(f"Password for store {args.store_id} ({args.username}): ")
            acc = upsert_store_account(
                db,
                args.store_id,
                args.username,
                pw,
                email=args.email,
                email_verified=args.email_verified,
                must_change_password=args.require_change,
            )
            print(f"Saved account '{acc.username}' ({acc.email}) for store {acc.store_id}.")
        elif args.cmd == "reset-temp":
            acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == args.store_id))
            uname = acc.username if acc else f"store{args.store_id}"
            email = acc.email if acc else f"store{args.store_id}@pharmamesh.local"
            temp_pw = generate_temp_password()
            upsert_store_account(db, args.store_id, uname, temp_pw, email=email, must_change_password=True)
            print(f"Temporary recovery password set for store {args.store_id} ({uname}): {temp_pw}")
            print("User will be required to change this password upon login.")
        elif args.cmd == "onboard":
            try:
                info = create_local_claim_token(db, args.store_id, args.email)
            except (RuntimeError, ValueError) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                sys.exit(1)
            print(f"Local onboarding prepared for Store {info['store_id']}: {info['store_name']}")
            print(f"Registered owner email : {info['email']}")
            print(f"Single-use claim token : {info['token']}")
            print(f"Expires at             : {info['expires_at']}")
            print(f"Direct onboarding URL  : {frontend_url()}/?claim_token={info['token']}")
            print("Note: Only the SHA-256 hash of this token was saved in the database.")


if __name__ == "__main__":
    main()
