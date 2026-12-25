"""Database selection, isolation, and static SQL adapter contract."""
import os
import unittest
from unittest.mock import Mock, patch

from app.core import Profile, Store
from app.database import PostgresDB


class DatabaseTests(unittest.TestCase):
    def test_explicit_memory_remains_isolated_with_hosted_url(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://invalid-test"}):
            a, b = Store(":memory:"), Store(":memory:")
            try:
                token = a.create(Profile(city="Bengaluru"))
                self.assertEqual(a.backend, "sqlite")
                self.assertIsNone(b.identity(token))
            finally:
                a.db.close()
                b.db.close()

    def test_env_sqlite_override(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://invalid-test",
                                     "TWIGGY_DB": ":memory:"}):
            store = Store()
            try:
                self.assertEqual(store.backend, "sqlite")
            finally:
                store.db.close()

    @patch("app.core.PostgresDB")
    def test_postgres_schema_and_url_selection(self, pg):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://test", "TWIGGY_DB": ""}):
            store = Store()
        self.assertEqual(store.backend, "postgresql")
        pg.assert_called_once_with("postgresql://test")
        db = pg.return_value
        db.begin.assert_called_once()
        db.commit.assert_called_once()
        statements = " ".join(call.args[0] for call in db.execute.call_args_list)
        self.assertIn("expires DOUBLE PRECISION", statements)
        self.assertIn("created DOUBLE PRECISION", statements)
        self.assertNotIn(" REAL ", statements)

    def test_bound_parameters_and_transaction_lock(self):
        db = PostgresDB.__new__(PostgresDB)
        db.driver = Mock()
        db.conn = Mock(closed=False, broken=False)
        db.in_transaction = False
        db.begin()
        db.execute("UPDATE carts SET items=? WHERE user_id=?", ("[]", "test"))
        db.commit()
        db.conn.execute.assert_any_call("SELECT pg_advisory_xact_lock(%s)", (db.LOCK_ID,))
        db.conn.execute.assert_any_call("UPDATE carts SET items=%s WHERE user_id=%s", ("[]", "test"))
        self.assertFalse(db.in_transaction)
