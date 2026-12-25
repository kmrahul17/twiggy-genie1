"""Small PostgreSQL adapter for the Store's static, parameterized SQL.

SQLite stays the isolated test/local default. PostgreSQL uses an advisory
transaction lock to preserve the same serialized-write invariant as SQLite
BEGIN IMMEDIATE, including across multiple independent connections.
"""
from contextlib import suppress

class DuplicateKeyError(Exception):
    """Database uniqueness constraint was violated."""

class PostgresDB:
    # Fixed application-specific lock; only held until COMMIT or ROLLBACK.
    LOCK_ID = 0x545749474759

    def __init__(self, url):
        import psycopg
        from psycopg.rows import dict_row
        self.driver = psycopg
        self.row_factory = dict_row
        self.url = url
        self.conn = None
        self.in_transaction = False
        self._connect()

    def _connect(self):
        self.conn = self.driver.connect(self.url, autocommit=True,
                                        row_factory=self.row_factory,
                                        connect_timeout=15,
                                        prepare_threshold=None)

    def _ensure(self):
        if self.conn is None or self.conn.closed or self.conn.broken:
            if self.in_transaction:
                raise RuntimeError("Database connection lost during transaction")
            self._connect()

    def execute(self, sql, args=()):
        # All templates are application-owned; values remain bound parameters.
        query = sql.replace("?", "%s")
        self._ensure()
        try:
            return self.conn.execute(query, args)
        except self.driver.errors.UniqueViolation as exc:
            raise DuplicateKeyError("Duplicate database key") from exc
        except (self.driver.OperationalError, self.driver.InterfaceError):
            # Safe to retry a standalone read after an idle disconnect. Never
            # retry mutations or a read within an in-flight transaction.
            if self.in_transaction or not sql.lstrip().upper().startswith("SELECT "):
                raise
            with suppress(Exception):
                self.conn.close()
            self._connect()
            return self.conn.execute(query, args)

    def begin(self):
        self._ensure()
        try:
            # Probe connection before BEGIN; Neon can disconnect idle clients.
            self.execute("SELECT 1")
            self.conn.execute("BEGIN")
            self.in_transaction = True
            self.execute("SELECT pg_advisory_xact_lock(?)", (self.LOCK_ID,))
        except BaseException:
            self.rollback()
            raise

    def commit(self):
        # Never automatically retry a commit with an uncertain outcome.
        try:
            self.conn.execute("COMMIT")
        except BaseException:
            with suppress(Exception):
                self.conn.close()
            raise
        finally:
            self.in_transaction = False

    def rollback(self):
        try:
            if self.conn and not self.conn.closed:
                self.conn.execute("ROLLBACK")
        except Exception:
            with suppress(Exception):
                self.conn.close()
        finally:
            self.in_transaction = False

    def close(self):
        if self.conn:
            self.conn.close()
