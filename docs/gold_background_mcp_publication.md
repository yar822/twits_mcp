# Gold Background MCP publication

For `GC1!` and `marketfeed`, omitting `version` returns the dataset selected by the Background index. The current default is `v4`, revision `v4-evidence-v629-v35-20230101-r2`, with 1,098 selected sources covering January 1, 2023–December 1, 2026 (UTC). Explicit `v3` still reads the 553-message v6.2.1 archive. BTC now has a separate [published Background default](btc_background_mcp_publication.md); other assets retain their existing default behavior.

The index is read on each relevant request. It points to a sealed descriptor that pins the completed decision file and summary by SHA256. Coverage, source text, judgment counts and provenance are checked locally. The API applies inclusive start/end and exclusive publication as_of, and reports actual selection and dataset availability separately. Reads never fetch messages or call models.

To publish a subsequent completed Gold Background run, get the current index identity, then publish under a new immutable revision ID.

```powershell
.venv\Scripts\python.exe -m twits_mcp.background_promotion_v2 identity
.venv\Scripts\python.exe -m twits_mcp.background_promotion_v2 publish --run <run-folder> --revision <new-v4-revision> --expected-index-sha256 <identity> --reason "<reason>"
```

The publisher verifies frozen run settings, sealed candidate inputs, exact original text and complete decisions. It writes a descriptor and atomically selects it in `worldview_create/background_versions/index.json`. The append-only publication journal records the previous and new revisions. Existing descriptors and data remain available for audit.

Restart an already-running MCP once to load the v4 reader and tool schema. Subsequent v4 dataset publications hot-load without a restart. Changes to the reader or tool code still need a restart.

Current revision was published and verified through the already-running MCP on2026-12-02UTC:1098exactsourceIDs/originaltext/judgmenttimes,coveragecomplete,duplicatecountsavailable,0downloads/models/restarts. Previousv4-evidence-v629-r1 remains in registry history. Newrunner2.1 publications use the versionedv2publisher for accurate pipeline/reuse lineage; legacy publisher remains preserved. Existing explicitly pinned construction/judge Background resources remain unchanged by a read-default publication. See [incremental guide](gold_background_high_recall_incremental_v1.md).
