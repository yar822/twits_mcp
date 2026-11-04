# Construction runner1.4 — include-only retrieval rollback

Restores the established include-only worldview contract, checks, preview and noun-inflection matcher for construction promptv2.5.7. Scoped include/exclude/unless objects are not part of the selected schema. Mechanism and observed-strength fields retain their original contract. Old schema identitylight-worldview-v2.5.4 is distinct from prompt identitylight-worldview-v2.5.7.

Direct-key processing from runner1.3 is unchanged: no mandatory health probes; transport failures local to requests; shared authentication/quota stops and pacing respected; finite recovery with inherited counters/cooldowns/deadline and proven-unsent-only retries. See worldview_construction_v4.md for recovery details. Keep all previous runners, frozen jobs and candidate outputs immutable.

Prepare/run via the stable worldview_create.job launcher. Selecting this compatibility runner authorizes no inference or publication. Schema/prompt mismatch fails before requests. No existing run is rebased or rerun by a settings rollback.
