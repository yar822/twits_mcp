# Wind Gate opt-in GLM and compact Background view

`external_jobs` now accepts `--configuration windgate-gold-glm-v1`.
Only its new headline requests use GLM-5.3 Low, without backup. The original
`windgate-gold-v1` profile remains Terra Low; active workflow defaults are
unchanged. Construction is not dispatched by this integration; its unused
configuration remains inherited and must not be interpreted as a GLM assignment.
The operator's local Wind Gate role profile separately selects GLM Low observers,
reconciliation and audits, and GLM High weekly review. The June20 published
worldview remains its original accepted GLM Max artifact.

```powershell
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs discover --configuration windgate-gold-glm-v1
.venv/Scripts/python.exe -B -m twits_mcp.external_jobs --registry research/external_jobs background-view --request-id gold-jun20-online-v2-background-520793cb8c5cab1efcf4
```

`background-view` is read-only. It verifies the complete canonical accepted
snapshot inside MCP, then returns `external-background-view-v1`: a deterministic
descriptor under64KiB, canonical source artifact ID/hash/path/availability,
request identity, counts and a separate representation hash. The current Gold
descriptor is2,813 bytes. It excludes the234,162-message inline filtering audit.
Full audits, source history, accepted decisions and original descriptor bytes
remain in MCP. Consumers must distinguish the compact representation's hash from
the canonical119,588,410-byte artifact hash. The fixture shows the wire format.

New GLM preparation uses version2.18 (`unattended_v29.py`). It allows only the
explicit hash-bound `external_bound_background` as a reference resource; every
other execution resource must still be copied. Full Background validation stays
inside MCP, and the original accepted hash/cohort/availability is unchanged.
All runner, capabilities, prompt and binding dependencies are frozen per job.
Version2.17, original named profile resources and all prior claims remain intact.
The public CLI uses the additive v2 selector/binding helper; the v1 selector was
restored to its original hash rather than weakening old resource verification.

Prepared and accepted jobs keep exact source IDs/text, prompt/resources, model,
reasoning, request hashes, attempt/correction budgets and actual availability.
The caller attaches those immutable references per processed item. Another
model uses another recipe/profile/run; no cross-model cache substitution occurs.

71 focused checks passed with model/process/network delivery disabled. The
optional local production recovery audit now supports both the original40 holds
and the operator-authorized completed recovery state. The bounded compact wire fixture is included. No active-default promotion, publication,
MCP/Relay restart or protected-stop reset occurred. The user separately authorized
Wind Gate's live GLM processing, which uses the existing shared Relay.

Further storage work: source-snapshot handles and cursor-based historical evidence
reads can reduce the caller's retained source-batch copies. This extension solves
the large inline Background descriptor and preparation duplication; it does not
claim a complete historical storage migration.
