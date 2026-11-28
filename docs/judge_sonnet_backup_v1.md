# Sonnet backup and the Gold judge processed pool

Runner v2.13 freezes Sonnet 5.5 Low as a separate Relay binding for new Gold
jobs. The primary judge finishes its own recovery first. Remaining
request-specific rejections, uncertain deliveries and exhausted technical
judgments can enter the final Sonnet stage once per primary run. Completed
primary judgments, semantic uncertainty, untouched work and backend-wide
stops retain their original handling.

Sonnet receives the exact original text, judge instructions, worldview and
weekly Background from the primary snapshot. It uses the existing batch size
and Relay admission policy, with its own validated seed and durable checkpoint.
A resumed parent reuses the sealed Sonnet stage and its recorded attempts.

The final `processed_pool/` contains seven-field judgments, a High subset, a
pending list, model-by-row provenance and a hash manifest. Primary and Sonnet
checkpoints remain separate audit records. The pooled result does not
automatically publish a mixed-model MCP dataset.
