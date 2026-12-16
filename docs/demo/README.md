# Assay walkthrough video

[Watch the Assay walkthrough](assay-demo.mp4) (14.5 seconds, 1440x900, captioned, no audio).

The recording uses the real Assay 1.10.0 web UI and the shipped examples. It shows:

1. Uploading a 2,000-record NDJSON batch, its Draft 2020-12 schema and team rules.
2. Running the check: 9,270 findings collapse into 19 ranked groups, with an editor
   mark at every finding.
3. Opening the top group to jump to the affected record.
4. Copying a Markdown ticket from the group.
5. Turning on redaction and re-running: values become shape tokens.
6. Editing the schema, which invalidates the old report so stale results cannot be
   shared.

To reproduce manually:

```powershell
cd C:\Users\zache\Claude\Projects\Zachery\assay
uv sync --extra dev --extra api --extra jira
uv run assay serve --port 8000
```

Open <http://127.0.0.1:8000>, upload `examples/demo-batch.ndjson`,
`examples/member.schema.json` and `examples/member.rules.yaml`, then run the check.

The video was generated from the committed `ui/src/main.js` bundle. Rebuild with
`cd ui; npm run build` after UI changes, then re-record the walkthrough.
