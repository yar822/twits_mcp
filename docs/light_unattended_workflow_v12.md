# Light judging client v2.2

This client harness uses [Relay](relay_scheduler.md) for API admission. It keeps
the v2.1 workflow task queues, batch20, ID-based acceptance, local JSON recovery,
post-plan correction rounds, stable cache prefix and durable validated seed.
It does not freeze or select a scheduler release. New jobs use the stable
`python -m worldview_judge.job` launcher. Existing frozen jobs require an audited
continuation to change clients; prompts and accepted results remain unchanged.
No publication or inference follows configuration promotion.
