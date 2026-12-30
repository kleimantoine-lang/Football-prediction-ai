import unittest

from src.statistics.prediction_history import save_prediction


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.query = ""
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, query, params=None):
        self.query = query
        self.params = params
        self.connection.statements.append(query)
        if "INSERT INTO public.prediction_history" in query and self.connection.insert_error:
            raise RuntimeError("simulated insert failure")

    def fetchone(self):
        if "information_schema.tables" in self.query:
            return (1,)
        if "SELECT id" in self.query:
            return self.connection.existing
        if "INSERT INTO public.prediction_history" in self.query:
            return (123,)
        return None


class FakeConnection:
    def __init__(self, existing=None, insert_error=False):
        self.existing = existing
        self.insert_error = insert_error
        self.statements = []
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def sample_result():
    return {
        "lambda_home": 1.2,
        "lambda_away": 0.9,
        "raw_probabilities": {"over_1.5": 0.7},
        "calibrated_probabilities": {"over_1.5": 0.7},
    }


class SavePredictionIdempotencyTests(unittest.TestCase):
    def call_save(self, connection):
        return save_prediction(
            connection=connection,
            match_id=16079,
            competition="Premier League",
            home_team="Everton FC",
            away_team="Manchester City FC",
            as_of_date="2026-12-29",
            result=sample_result(),
            bookmaker_odds={},
        )

    def test_existing_match_returns_original_id_without_insert(self):
        connection = FakeConnection(existing=(15,))
        result = self.call_save(connection)
        self.assertEqual(result, 15)
        self.assertFalse(any("INSERT INTO public.prediction_history" in q for q in connection.statements))
        self.assertEqual(connection.commits, 1)
        self.assertEqual(connection.rollbacks, 0)
        self.assertTrue(any("pg_advisory_xact_lock" in q for q in connection.statements))

    def test_new_match_is_inserted_and_committed(self):
        connection = FakeConnection(existing=None)
        result = self.call_save(connection)
        self.assertEqual(result, 123)
        self.assertTrue(any("INSERT INTO public.prediction_history" in q for q in connection.statements))
        self.assertEqual(connection.commits, 1)
        self.assertEqual(connection.rollbacks, 0)

    def test_insert_failure_rolls_back_and_propagates(self):
        connection = FakeConnection(existing=None, insert_error=True)
        with self.assertRaisesRegex(RuntimeError, "simulated insert failure"):
            self.call_save(connection)
        self.assertEqual(connection.commits, 0)
        self.assertEqual(connection.rollbacks, 1)


if __name__ == "__main__":
    unittest.main()
