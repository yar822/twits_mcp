# Gold Background MCP publication

For `GC1!` and `marketfeed`, omitting `version` returns the dataset selected by the Background index. The current default is `v4`, revision `v4-evidence-v629-r1`, with 652 selected sources. Explicit `v3` still reads the 553-message v6.2.1 archive. Other assets retain their existing default behavior.

The index is read on each relevant request. It points to a sealed descriptor that pins the completed decision file and summary by SHA256. Coverage, source text, judgment counts and provenance are checked locally. The API applies inclusive start/end and exclusive publication as_of, and reports actual selection and dataset availability separately. Reads never fetch messages or call models.

To publish a subsequent completed Gold Background run, get the current index identity, then publish under a new immutable revision ID.

```powershell
.venv\Scripts\python.exe -m twits_mcp.background_promotion identity
.venv\Scripts\python.exe -m twits_mcp.background_promotion publish --run <run-folder> --revision <new-v4-revision> --expected-index-sha256 <identity> --reason "<reason>"
```

The publisher verifies frozen run settings, sealed candidate inputs, exact original text and complete decisions. It writes a descriptor and atomically selects it in `worldview_create/background_versions/index.json`. The append-only publication journal records the previous and new revisions. Existing descriptors and data remain available for audit.

Restart an already-running MCP once to load the v4 reader and tool schema. Subsequent v4 dataset publications hot-load without a restart. Changes to the reader or tool code still need a restart.
