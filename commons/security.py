"""Generic security primitives.

Password hashing lives here (rather than under any one module) because
multiple modules may need to verify passwords or hash secrets. JWT token
helpers live alongside the auth module since they are tied to the auth
flow specifically.

We use the `bcrypt` library directly rather than passlib — passlib is
unmaintained (last release 2020) and breaks against bcrypt >= 4.
"""

import bcrypt


def hash_password(plain_password: str) -> str:
    """Return a bcrypt hash for the given plaintext password."""
    password_bytes = plain_password.encode("utf-8")
    salt = bcrypt.gensalt()
    hashed_bytes = bcrypt.hashpw(password_bytes, salt)
    return hashed_bytes.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Return True if the plaintext matches the stored hash."""
    password_bytes = plain_password.encode("utf-8")
    hashed_bytes = hashed_password.encode("utf-8")
    return bcrypt.checkpw(password_bytes, hashed_bytes)
