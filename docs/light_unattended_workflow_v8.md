# Unattended judge v1.7 — request-owned recovery

New jobs use the settings-selected `unattended_v8.py` via
`python -m worldview_judge.job`. Judge/model/fields/cache layout are unchanged.
The existing three-attempt cycles, ten-minute failed-cycle wait and one-hour
native-progress deadline remain as described in [v1.6](light_unattended_workflow_v7.md).

Transport release now runs inside one SQLite transaction. It skips tokens already
released and requires the source's latest submitted request to be the exact
request whose hash-validated no-delivery proof is being used. Its own outcome must
hold that ID as a backend stop. Newer unknown, partial, rejected, running or
accepted attempts cannot borrow older proof. Correction counters are decremented
once and only when the owning request's pass matches the checkpoint. A durable
release ledger records token, affected IDs, proof hash and timestamp. Old attempts
are never edited.

Failed v1.6 jobs require new audited continuations. Import accepted judgments with
their original availability and nested provenance. Preserve the failed parent
audits. Reconstruct consumed corrections from actual attempts, excluding only
positively proven-undelivered attempts; do not trust the defective old counters
or release list. Hold unresolved older delivery and provider rejections even when
a newer attempt is safely unsent. Preserve every historical violation in migration
evidence. New final audits cover continuation requests and verified immutable
imports, and do not claim that historical replay never happened.

Do not inject this code into frozen jobs or bypass their failed audits. Publication,
service management and a new backend are outside this change.
