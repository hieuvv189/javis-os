"""Regression baseline for duplicate wrappers; never uses the production ledger.

Run directly with Python. The known nested-wrapper defect is an expected failure,
not an accepted fix. Remove that marker when the routing fix lands.
"""
import asyncio
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import once_ledger as ledger


class NestedWrapperTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="javis-ledger-regression-")
        ledger.configure(Path(self.temp.name) / "ledger.sqlite3")
        self.calls = 0
        self.job = "kanban:test-nested-wrapper"
        self.args = {"op": "source"}

    def tearDown(self):
        # configure closes the current connection, including its WAL files.
        ledger.configure(Path(self.temp.name) / "closed.sqlite3")
        self.temp.cleanup()

    async def handler(self, args):
        self.calls += 1
        return "handled"

    async def invoke(self, handler=None, args=None):
        return await ledger.run("javis_improve", self.args if args is None else args,
                                handler or self.handler, job=self.job)

    @unittest.expectedFailure
    async def test_nested_wrappers_reach_handler_once(self):
        async def inner(args):
            return await self.invoke()

        result = await self.invoke(inner)
        self.assertEqual((result, self.calls), ("handled", 1))

    async def test_concurrent_duplicate_is_blocked(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def slow(args):
            self.calls += 1
            entered.set()
            await release.wait()
            return "handled"

        first = asyncio.create_task(self.invoke(slow))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            second = await self.invoke()
        finally:
            release.set()
            result = await first
        self.assertEqual((result, second, self.calls), ("handled", ledger.BUSY_NOTE, 1))

    async def test_child_task_cannot_bypass_deduplication(self):
        child_results = []

        async def parent(args):
            self.calls += 1
            child_results.append(await asyncio.create_task(self.invoke()))
            return "handled"

        self.assertEqual(await self.invoke(parent), "handled")
        self.assertEqual(child_results, [ledger.BUSY_NOTE])
        self.assertEqual(self.calls, 1)

    async def test_success_is_replayed_with_normalized_arguments(self):
        self.assertEqual(await self.invoke(args={"op": "source", "reason": "test"}), "handled")
        replay = await self.invoke(args={"reason": "test", "op": "source"})
        self.assertEqual(replay, ledger.DONE_NOTE + "handled")
        self.assertEqual(self.calls, 1)

    async def test_uncertain_outcome_is_not_retried(self):
        async def timeout(args):
            self.calls += 1
            raise TimeoutError("test transport timeout")

        with self.assertRaises(TimeoutError):
            await self.invoke(timeout)
        self.assertEqual(await self.invoke(), ledger.UNKNOWN_NOTE)
        self.assertEqual(self.calls, 1)

    async def test_definite_failure_can_be_retried(self):
        async def refused(args):
            self.calls += 1
            return "ERROR: denied before execution"

        self.assertEqual(await self.invoke(refused), "ERROR: denied before execution")
        self.assertEqual(await self.invoke(), "handled")
        self.assertEqual(self.calls, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
