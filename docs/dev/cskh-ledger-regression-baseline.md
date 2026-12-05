# CSKH nested-wrapper regression baseline

This branch prepares regression coverage for the owner's CSKH repair request
17581. It also verifies that the connected GitHub account can write a useful
change to a separate branch of `hieuvv189/javis-os`.

Base: `c9c3dfc781c827bcc8b49b217d01177b6ef9d7c0`.

Run `python tests/python/test_once_ledger_nested_wrappers.py`.

The nested-wrapper case requires one handler execution and a successful result.
It is marked `expectedFailure` because the baseline returns `BUSY_NOTE` before
the handler runs. This marker documents an unresolved defect, not a successful
repair. A fix that makes this test pass produces an unexpected success until the
marker is removed. The other five cases protect concurrent and child-task
duplicates, replay normalization, uncertain outcomes, and safe retries.

All ledger writes use a temporary database. No customer messages or production
ledger changes are made. This is an isolated ledger test, not hub/plugin or
deployed-image acceptance. A routing-layer fix also needs integration coverage.

This branch changes tests and documentation only. Repository selection, verified
owner delegation, source attachment for team turns, and the nested-wrapper
implementation remain to be fixed and tested before merge/build. Preserve the
existing bot tool restrictions from the base commit. Do not merge this baseline
as though it were the full repair.

Rollback before merge: abandon this branch; `main` and the running image are
unchanged. Any later implementation must record its own commit and image digest.
