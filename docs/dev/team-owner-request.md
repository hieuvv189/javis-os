# Owner-requested team improvements

Team Work/Help turns retain group identity (`la_chu=false`). Only `javis_improve`
accepts a separate, host-issued delegation; membership, Full mode and leader role
alone grant no improvement authority. Customer-bot tool restrictions are unchanged.

The runner reads the current team, task, step, turn and owner message from stores.
Supported sources are owner-created `msg:session:id` jobs, chat-created
`chat:session:id` jobs and `leader:turn#opN` jobs whose completed, applied leader
reply points to a stored owner/user message in the same session. Autonomous leader
turns, proposal/pulse/mandate sources and missing or ambiguous history fail closed.
The resolver never follows citations or claimed owner identifiers in model text.

A random in-process capability binds the origin message to the current team, brain,
job revision, attempt, step, assignee and execution. The original request, task
intent/title, step brief and work mode are pinned by a scope digest. Each improvement
call re-reads the stores. Cancellation, reassignment, amendment, member removal,
team suspension, ended turns and source changes invalidate the delegation. The
capability is removed in `finally`; CLI correlation keys preserve it only while
that host execution is live. It is not an extra field a model can supply to a tool.

The plugin also checks the destination brain. Source attachment uses the verified
owner session, not a model-provided `chat_id`; saved changes include origin and
assignment identifiers plus scope digest in their actor audit. Existing path guards,
mode checks, tool gates and duplicate-operation protection still apply.

This verifies **who requested the assigned work and which execution may perform
it**, not the meaning of free-form instructions. It does not turn a request to inspect
into permission to edit, interpret business constraints, or grant deploy/payment
permission. The agent must follow the original request and step scope; gated mode
still requires its normal action approval. There is no new global owner privilege,
no database migration, and no live-deployment change in this patch.

Verification: `python tests/run.py team_owner_request --py -v` uses real temporary
SQLite stores and runner preparation, the unchanged engine-binding function extracted
from `main.py`, and the real improvement handler. Source attachment alone is an inert
sink. The separate `team_gate_factory_0207` suite exercises the real engine factory.
Full/gated fixtures are not a claim of deployed end-to-end acceptance.

Rollback: revert the integration commit and rebuild through the normal deployment
process. No production records or existing authorizations require migration/cleanup.
