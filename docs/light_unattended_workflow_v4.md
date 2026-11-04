# Unattended runner v1.3: authorized retrospective warm-up

The finite runner retains v1.2 dispatch, cache layout, validated seed, two workers,
shared pacing, local recovery, initial-pass barrier, bounded corrective rounds,
checkpoints and failure handling. Use `python -m worldview_judge.job`.

Earlier-than-worldview-cutoff inputs still fail by default. A user-authorized
retrospective warm-up can carry `asset_settings.retrospective_authorization` in
its frozen settings, with exact asset, start, exclusive end, worldview SHA256,
`risk_accepted=true`, `purpose="prior_seven_day_gate_warmup"` and authorization
UTC time. The entire window must end by the worldview cutoff. The protocol
records this exception separately; it is never represented as historical
as-of availability. Model inputs remain numeric source ID and full text only.

For a historical judge binding, prepare through a logged temporary settings
selection and restore the current settings immediately after freezing the job.
Execute/resume only the resulting frozen job. Such a selection never authorizes
additional inference by itself. Existing frozen runners and runs are unchanged.

See [v1.2 settings behavior](light_unattended_workflow_v3.md) and
[complete operating guide](light_unattended_workflow_v1.md).
