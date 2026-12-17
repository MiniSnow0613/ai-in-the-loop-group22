"""Set or change the board's shared password. Run: python backend/set_password.py

Applies at once, without a restart, and logs everyone out.
"""
import getpass
import sys

import auth


def main():
    password = getpass.getpass(f"New board password (at least {auth.MIN_PASSWORD_LENGTH} characters): ")
    if getpass.getpass("Repeat it: ") != password:
        sys.exit("The passwords do not match. Nothing was changed.")
    try:
        auth.save_password(password)
    except ValueError as e:
        sys.exit(f"{e} Nothing was changed.")
    print("Password saved.")


if __name__ == "__main__":
    main()
