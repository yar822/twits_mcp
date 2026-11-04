# Light judging recovery workflow v2

Updated 28 October 2026 UTC. Supersedes v1's blanket backend-error stops. The
seven output fields, exact-ID mapping, canonical original text and grading rules
are unchanged. Earlier frozen code, bundles and run evidence remain immutable.

1. Freeze the full initial source plan and exact judge/worldview/cache settings.
   On continuation, verify and reuse saved requests/responses. Send only untouched
   batches; never restart the initial plan or rejudge accepted sources.
2. Diagnose actual response scope with `light_failure_scope_v1.py`. HTTP400/code1301
   is request-specific, even if the adapter's generic flag says fatal_backend.
   Preserve that batch pending and continue untouched work. Never resend rejected
   inputs, change their wording to force acceptance, reset a shared stop or change
   backend implicitly. Hold partial/uncertain delivery without replay as well.
   Genuine authentication/quota/key-wide failure stops the affected backend.
3. After every initial batch has an attempted or inherited outcome, perform local
   recovery. Decode complete JSON, retain narrowly audited syntax normalization,
   validate rows independently, attach original text by exact unique ID, preserve
   returned echo/evidence. Duplicate/unknown IDs and missing fields remain pending.
4. Separate **held** sources from **retry-eligible technical** failures. Rejected
   batches and uncertain delivery never enter the correction queue. Valid semantic
   uncertain/pending judgments are not failures and are not retried.
5. Process eligible failures individually in up to three post-plan rounds, one
   correction per unresolved source per round. Finish each round before the next.
   Require expected ID, all seven fields and original/whitespace-equivalent text.
   Content rejection during a correction moves that source permanently to held;
   continue correcting other sources. Do not reprocess an accepted correction.
6. Save accepted judgments, technical failures and held rejections separately,
   along with raw response references, source-level provenance, round/attempt
   counts, coverage, cache usage and measured time. Report held results explicitly
   rather than claiming full usable coverage. Do not publish or activate implicitly.

Use the same stable system prefix, ephemeral cache marker, numeric-ID/full-text
source allowlist, real validated seed, two workers, normal shared one-second
starts and existing cooldowns/circuit breakers. A rejected seed is not a validated
cache seed. Only proven pre-delivery transport failures get bounded transport
recovery; model output correction is a separate application phase.

The reusable command for a completed compatible initial pass is:

```powershell
.venv\Scripts\python.exe -m worldview_judge.light_postprocess_v2 prepare --parent <completed-run> --output <new-recovery-run> --max-corrections 3
.venv\Scripts\python.exe -m worldview_judge.light_postprocess_v2 run --output <new-recovery-run>
```

The current Gold continuation uses
`worldview_judge/light_gold_through20260220_v3.py`, initial harness v1.2, judgev2.8,
reviewed Goldv2.5.4, ZCodeCLI/GLM-5.3Low. It inherits the prior seven requests and
keeps the original 600 judgments; its original 20 rejected inputs stay pending.
No content-rejected source is retried. Output recovery remains
`light-seven-field-recovery-v1.0`; the scope classifier and corrective round
controller are separately versioned. See [v1](light_worldview_judge_workflow_recovery_v1.md)
for unchanged detailed output-normalization rules.
