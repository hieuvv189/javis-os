# Team plugin ledger handoff

The hub records dangerous team tool calls before dispatch. The plugin host also records
full-access actions. Previously, the inner record lookup saw the outer call as busy and
never reached the handler.

The hub now names the plugin wrapper as a one-use delegate. The ledger holds that handoff
only in memory, keyed by the same job/tool/normalized-arguments fingerprint and the exact
asyncio task. The plugin wrapper consumes it before invoking the handler. The outer layer
owns the durable result and handles success, definite failure, cancellation and uncertainty.

This is not general ledger reentrancy. A nested call without an explicit matching wrapper,
a recursive call from the handler, a second attempt to consume the handoff, or a child task
still meets the existing busy/replay/unknown checks. Ordinary Kanban calls still record at
the plugin layer. Mixed-mode team reads retain the outer record. Permission and precondition
checks remain in the plugin host before the handoff can be consumed.

No persistent ledger schema changes or existing record resets are needed. Production locks
must not be cleared based only on a busy response.

Run `python tests/run.py once_ledger_nested_wrappers -v` for real-wrapper regression tests.
Run the Kanban once-only, team restart and plugin host suites before integration. These use
temporary stores and fake handlers; they do not establish deployment or owner authorization.

To roll back after integration, revert the commit containing this patch and rebuild the image.
Do not reset unrelated changes or delete the persistent ledger.
