"""Password verification and durable local administrator sessions."""
import hashlib
import re
import secrets
import time
from dataclasses import dataclass

from sqlalchemy import Boolean, Column, ForeignKey, Integer, MetaData, String, Table, select

DEFAULT_USERNAME = 'admin'
DEFAULT_PASSWORD = '123456'
SESSION_SECONDS = 12 * 60 * 60
MAX_FAILURES = 5
LOCK_SECONDS = 60
COOKIE_NAME = 'qw_local_session'
HASH_VERSION = 'scrypt-v1'

metadata = MetaData()
users = Table(
    'auth_users', metadata, Column('username', String, primary_key=True),
    Column('password_hash', String), Column('password_change_required', Boolean),
    Column('failed_attempts', Integer), Column('locked_until', Integer),
)
sessions = Table(
    'auth_sessions', metadata, Column('id', String, primary_key=True),
    Column('username', ForeignKey('auth_users.username')), Column('expires_at', Integer),
)


def clock():
    return int(time.time())


def derive(password, salt):
    # OWASP's scrypt profile with a 32 MiB memory cost and p=3.
    return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=2**15, r=8, p=3,
                          dklen=32, maxmem=64 * 1024**2)


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f'{HASH_VERSION}${salt.hex()}${derive(password, salt).hex()}'


def verify_password(password, encoded):
    version, salt_hex, digest_hex = encoded.split('$')
    if version != HASH_VERSION:
        raise ValueError('Unsupported password hash')
    salt, digest = bytes.fromhex(salt_hex), bytes.fromhex(digest_hex)
    if len(salt) != 16 or len(digest) != 32:
        raise ValueError('Invalid password hash')
    return secrets.compare_digest(derive(password, salt), digest)


def token_digest(token):
    if token is None or not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        return None
    return hashlib.sha256(token.encode('ascii')).hexdigest()


@dataclass(frozen=True, slots=True)
class AuthSession:
    id: str
    username: str
    expires_at: int


@dataclass(frozen=True, slots=True)
class AuthResult:
    token: str | None = None
    session: AuthSession | None = None
    revoked: tuple[str, ...] = ()
    reason: str | None = None
    retry_after: int = 0


class AuthRepository:
    def __init__(self, engine):
        self.engine = engine

    @staticmethod
    def _current(connection, identity, now):
        row = connection.execute(select(
            sessions.c.id, sessions.c.username, sessions.c.expires_at,
        ).join(users).where(sessions.c.id == identity, sessions.c.expires_at > now)).one_or_none()
        return AuthSession(*row) if row else None

    def current(self, token):
        identity = token_digest(token)
        if identity is None:
            return None
        with self.engine.connect() as connection:
            return self._current(connection, identity, clock())

    @staticmethod
    def _lock_account(connection):
        condition = users.c.username == DEFAULT_USERNAME
        # SQLite acquires a write lock before checking the counters or verifying passwords.
        connection.execute(users.update().where(condition).values(failed_attempts=users.c.failed_attempts))
        return connection.execute(select(users).where(condition)).mappings().one()

    @staticmethod
    def _failed(connection, account, now):
        attempts = account['failed_attempts'] + 1
        locked = attempts >= MAX_FAILURES
        connection.execute(users.update().where(users.c.username == account['username']).values(
            failed_attempts=0 if locked else attempts, locked_until=now + LOCK_SECONDS if locked else 0,
        ))
        return AuthResult(reason='throttled' if locked else 'invalid', retry_after=LOCK_SECONDS if locked else 0)

    @staticmethod
    def _new_session(connection, username, revoked=()):
        now = clock()
        token = secrets.token_urlsafe(32)
        identity = token_digest(token)
        expires = now + SESSION_SECONDS
        expired = connection.execute(sessions.delete().where(sessions.c.expires_at <= now).returning(sessions.c.id)).scalars()
        revoked = tuple(revoked) + tuple(expired)
        connection.execute(sessions.insert().values(id=identity, username=username, expires_at=expires))
        return AuthResult(token, AuthSession(identity, username, expires), revoked)

    def login(self, username, password, previous_token):
        with self.engine.begin() as connection:
            account = self._lock_account(connection)
            now = clock()
            remaining = account['locked_until'] - now
            if remaining > 0:
                return AuthResult(reason='throttled', retry_after=remaining)
            password_ok = verify_password(password, account['password_hash'])
            if username != account['username'] or not password_ok:
                return self._failed(connection, account, now)
            connection.execute(users.update().where(users.c.username == username).values(failed_attempts=0, locked_until=0))
            previous = token_digest(previous_token)
            revoked = connection.execute(sessions.delete().where(sessions.c.id == previous).returning(sessions.c.id)).scalars()
            return self._new_session(connection, username, tuple(revoked))

    def change_password(self, identity, current, new):
        with self.engine.begin() as connection:
            account = self._lock_account(connection)
            now = clock()
            active = self._current(connection, identity, now)
            if active is None:
                return AuthResult(reason='unauthorized')
            remaining = account['locked_until'] - now
            if remaining > 0:
                return AuthResult(reason='throttled', retry_after=remaining)
            if not verify_password(current, account['password_hash']):
                return self._failed(connection, account, now)
            if new == current:
                return AuthResult(reason='same_password')
            connection.execute(users.update().where(users.c.username == active.username).values(
                password_hash=hash_password(new), password_change_required=False, failed_attempts=0, locked_until=0,
            ))
            revoked = connection.execute(sessions.delete().where(
                sessions.c.username == active.username,
            ).returning(sessions.c.id)).scalars()
            return self._new_session(connection, active.username, tuple(revoked))

    def logout(self, identity):
        with self.engine.begin() as connection:
            return tuple(connection.execute(
                sessions.delete().where(sessions.c.id == identity).returning(sessions.c.id),
            ).scalars())
