"""Explicit effort validation for new Relay clients."""
CLAUDE_EFFORTS = {
    'claude-sonnet-4-6': ('low', 'medium', 'high'),
    'claude-sonnet-5-5': ('low', 'medium', 'high', 'xhigh', 'max'),
    'claude-haiku-5-5': ('low', 'medium', 'high', 'xhigh', 'max'),
}
CODEX_EFFORTS = {
    'gpt-6-luna': ('low', 'medium', 'high', 'xhigh', 'max'),
    'gpt-6.1-terra': ('low', 'medium', 'high', 'xhigh', 'max', 'ultra'),
    'gpt-6.1-sol': ('low', 'medium', 'high', 'xhigh', 'max', 'ultra'),
}


def validate(backend, model, effort):
    if backend == 'openrouter':
        if not isinstance(model, str) or not model.strip() or not isinstance(effort, str) or not effort.strip():
            raise ValueError('Explicit OpenRouter model and effort strings required')
        return effort
    if backend == 'claude_cli':
        supported = CLAUDE_EFFORTS.get(model, ())
    elif backend == 'codex_cli':
        supported = CODEX_EFFORTS.get(model, ())
    elif backend == 'zcode_cli':
        supported = ('low', 'high', 'max') if model in ('GLM-5.3', 'GLM-5.3-Flash', 'GLM-5.4') else ()
    else:
        supported = ()
    if not isinstance(effort, str) or effort not in supported:
        raise ValueError(f'Unsupported effort {effort!r} for {backend}/{model}; supported {supported}')
    return effort
