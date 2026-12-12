"""Create an organisation and its first user from the command line."""
import getpass
import sys
from pwdlib import PasswordHash
from .database import Session
from .models import Organisation, User

if len(sys.argv) != 3:
    raise SystemExit("Usage: python -m app.create_user ORGANISATION EMAIL")
password = getpass.getpass("Password: ")
if len(password) < 12:
    raise SystemExit("Password must contain at least 12 characters")
with Session.begin() as db:
    org = Organisation(name=sys.argv[1])
    db.add(org)
    db.flush()
    db.add(User(organisation_id=org.id, email=sys.argv[2].lower(), password_hash=PasswordHash.recommended().hash(password), role="admin"))
    print("Organisation ID:", org.id)
