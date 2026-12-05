"""One-use hub/plugin handoffs preserve duplicate and uncertain-write protection.

Uses the real hub and plugin wrappers with a local fake handler, temporary state,
and no network calls. Run with python tests/run.py once_ledger_nested_wrappers -v.
"""
from _paths import ROOT, SERVER  # noqa: F401
import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import mcp_hub
import once_ledger as ledger
import plugins_host
import turn_context


class NestedWrapperTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="javis-nested-ledger-")
        ledger.configure(Path(self.temp.name) / "ledger.sqlite3")
        self.token = turn_context.bind({"job": "team:test-wrappers", "session_id": "test"})
        self.calls = 0
        self.args = {"op": "write"}
        self.mark = patch.object(mcp_hub.turn_ledger, "mark_acted").start()
        self.delivery = patch("delivery_ledger.note_call").start()
        patch("bot_images.note_tool_result").start()

    def tearDown(self):
        self.assertEqual(ledger._delegations, {})
        turn_context.reset(self.token)
        patch.stopall()
        ledger.configure(Path(self.temp.name) / "closed.sqlite3")
        self.temp.cleanup()

    async def handler(self, args, ctx=None):
        self.calls += 1
        return "handled"

    def route(self, handler=None, mode="full", **options):
        tool = dict(name="test_write", handler=handler or self.handler, min_mode="full")
        tool.update(options)
        inner = plugins_host._make_call(tool, SimpleNamespace(vault_root=self.temp.name), mode)
        return mcp_hub._outside_plugin_call("test_write", inner)

    def records(self):
        return [dict(row) for row in ledger._conn().execute("SELECT * FROM writes")]

    async def test_real_wrappers_reach_handler_once_and_replay(self):
        route = self.route()
        self.assertEqual(await route(self.args), "handled")
        self.assertEqual(await route(dict(self.args)), ledger.DONE_NOTE + "handled")
        self.assertEqual(self.calls, 1)
        self.assertEqual([r["status"] for r in self.records()], [ledger.SUCCEEDED])
        self.assertEqual(self.mark.call_count, 2)

    async def test_real_wrappers_normalize_empty_arguments(self):
        route = self.route()
        self.assertEqual(await route(None), "handled")
        self.assertEqual(await route({}), ledger.DONE_NOTE + "handled")
        self.assertEqual(self.calls, 1)

    async def test_real_concurrent_duplicate_is_blocked(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def slow(args, ctx):
            self.calls += 1
            entered.set()
            await release.wait()
            return "handled"
        route = self.route(slow)
        task = asyncio.create_task(route(self.args))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            self.assertEqual(await route(self.args), ledger.BUSY_NOTE)
        finally:
            release.set()
            self.assertEqual(await task, "handled")
        self.assertEqual(self.calls, 1)

    async def test_child_task_cannot_consume_handoff(self):
        async def dispatch(args):
            child = await asyncio.create_task(ledger.run("test_write", args, self.handler, wrapper="plugin"))
            self.assertEqual(child, ledger.BUSY_NOTE)
            return await ledger.run("test_write", args, self.handler, wrapper="plugin")
        self.assertEqual(await ledger.run("test_write", self.args, dispatch, delegate_to="plugin"), "handled")
        self.assertEqual(self.calls, 1)

    async def test_handoff_is_single_use(self):
        async def dispatch(args):
            self.assertEqual(await ledger.run("test_write", args, self.handler, wrapper="plugin"), "handled")
            self.assertEqual(await ledger.run("test_write", args, self.handler, wrapper="plugin"), ledger.BUSY_NOTE)
            return "handled"
        self.assertEqual(await ledger.run("test_write", self.args, dispatch, delegate_to="plugin"), "handled")
        self.assertEqual(self.calls, 1)

    async def test_same_task_recursion_from_handler_is_blocked(self):
        async def recursive(args, ctx):
            self.calls += 1
            self.assertEqual(await route(args), ledger.BUSY_NOTE)
            return "handled"
        route = self.route(recursive)
        self.assertEqual(await route(self.args), "handled")
        self.assertEqual(self.calls, 1)

    async def test_unnamed_or_wrong_wrapper_cannot_consume_handoff(self):
        async def dispatch(args):
            for wrapper in ("", "other"):
                self.assertEqual(await ledger.run("test_write", args, self.handler, wrapper=wrapper), ledger.BUSY_NOTE)
            return await ledger.run("test_write", args, self.handler, wrapper="plugin")
        self.assertEqual(await ledger.run("test_write", self.args, dispatch, delegate_to="plugin"), "handled")
        self.assertEqual(self.calls, 1)

    async def test_unmarked_nested_run_remains_blocked(self):
        async def dispatch(args):
            self.assertEqual(await ledger.run("test_write", args, self.handler, wrapper="plugin"), ledger.BUSY_NOTE)
            return "handled"
        self.assertEqual(await ledger.run("test_write", self.args, dispatch), "handled")
        self.assertEqual(self.calls, 0)

    async def test_gate_refusal_never_reaches_handler(self):
        with patch("team_gate.hub_check", return_value=(False, "ERROR: approval required")):
            result = await self.route(mode="gated")(self.args)
        self.assertEqual(result, "ERROR: approval required")
        self.assertEqual(self.calls, 0)

    async def test_gate_approval_reaches_handler_once(self):
        with patch("team_gate.hub_check", return_value=(True, "")):
            self.assertEqual(await self.route(mode="gated")(self.args), "handled")
        self.assertEqual(self.calls, 1)

    async def test_lower_permission_never_reaches_handler(self):
        self.assertTrue((await self.route(mode="suggest")(self.args)).startswith("ERROR:"))
        self.assertEqual(self.calls, 0)

    async def test_precondition_refusal_then_retry(self):
        self.assertEqual(await self.route(check_fn=lambda: "denied")(self.args), "ERROR: denied")
        self.assertEqual(await self.route()(self.args), "handled")
        self.assertEqual(self.calls, 1)

    async def test_definite_failure_can_retry(self):
        async def fail(args, ctx):
            self.calls += 1
            return "ERROR: rejected before execution"
        self.assertTrue((await self.route(fail)(self.args)).startswith("ERROR:"))
        self.assertEqual(await self.route()(self.args), "handled")
        self.assertEqual(self.calls, 2)

    async def test_timeout_does_not_retry(self):
        async def timeout(args, ctx):
            self.calls += 1
            raise TimeoutError("test timeout")
        self.assertTrue((await self.route(timeout)(self.args)).startswith("ERROR:"))
        self.assertEqual(await self.route()(self.args), ledger.UNKNOWN_NOTE)
        self.assertEqual(self.calls, 1)

    async def test_cancel_does_not_retry(self):
        entered = asyncio.Event()
        async def pending(args, ctx):
            self.calls += 1
            entered.set()
            await asyncio.Event().wait()
        task = asyncio.create_task(self.route(pending)(self.args))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(await self.route()(self.args), ledger.UNKNOWN_NOTE)
        self.assertEqual(self.calls, 1)

    async def test_orphan_started_does_not_retry(self):
        fp = ledger.fingerprint(ledger.current_job(), "test_write", self.args)
        ledger._conn().execute("INSERT INTO writes(fp,job,tool,status,boot,started_at) VALUES(?,?,?,?,?,?)",
                               (fp, ledger.current_job(), "test_write", ledger.STARTED, "old-process", 1))
        ledger._conn().commit()
        self.assertEqual(await self.route()(self.args), ledger.UNKNOWN_NOTE)
        self.assertEqual(self.calls, 0)

    async def test_distinct_arguments_and_normalized_order(self):
        route = self.route()
        self.assertEqual(await route({"op": "write", "target": "one"}), "handled")
        self.assertEqual(await route({"target": "one", "op": "write"}), ledger.DONE_NOTE + "handled")
        self.assertEqual(await route({"op": "write", "target": "two"}), "handled")
        self.assertEqual(self.calls, 2)

    async def test_kanban_still_deduplicates_at_plugin(self):
        token = turn_context.bind({"job": "kanban:test"})
        try:
            route = self.route()
            self.assertEqual(await route(self.args), "handled")
            self.assertEqual(await route(self.args), ledger.DONE_NOTE + "handled")
        finally:
            turn_context.reset(token)
        self.assertEqual(self.calls, 1)

    async def test_no_job_remains_passthrough(self):
        token = turn_context.bind({})
        try:
            route = self.route()
            self.assertEqual(await route(self.args), "handled")
            self.assertEqual(await route(self.args), "handled")
        finally:
            turn_context.reset(token)
        self.assertEqual(self.calls, 2)
        self.assertEqual(self.records(), [])

    async def test_mixed_mode_read_keeps_outer_protection(self):
        route = self.route(min_mode="readonly", op_modes={"list": "readonly", "write": "full"})
        self.assertEqual(await route({"op": "list"}), "handled")
        self.assertEqual(await route({"op": "list"}), ledger.DONE_NOTE + "handled")
        self.assertEqual(self.calls, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
