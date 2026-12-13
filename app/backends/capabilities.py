"""Tri-state capability evidence: None means unverified, never supported."""
import copy

DEDICATED='PLaMo Dedicated Backend'
FEATURES=('translation','review','system_prompt','json_output','json_schema','thinking_control','context','terminology','batch','streaming')
def profile(settings):
    from app.backends.registry import specification
    override=specification(settings['backend']).get('capabilities')
    if override:return copy.deepcopy(override)
    if settings['backend']==DEDICATED:
        return {'id':'plamo3-pfml3-completions-v1','kind':'dedicated_translation',
            **dict(zip(FEATURES,[True,False,False,False,False,False,True,True,False,False])),
            'languages':['en','ja'],'max_context':32768,
            'parameters':['temperature','max_tokens','seed','repeat_penalty'],
            'evidence':'Official PLaMo PFML3 model card + existing verified llama.cpp client. Backend exposes en/ja, one unit per request; native streaming/batching not implemented.',
            'reasons':{'review':'Translation-only model; select an independent Chat reviewer.',
                'system_prompt':'Use PFML3 context instead of a Chat system role.',
                'json_schema':'Model emits plain text. IDs, hashes and JSON belong to Python.',
                'thinking_control':'No verified thinking toggle in this translation protocol.',
                'batch':'This client binds exactly one source to each plain response.',
                'streaming':'Not implemented by this client.'}}
    known=settings['backend']=='Ollama' and settings.get('model','').lower()=='qwen3:8b'
    return {'id':'ollama-qwen3-verified' if known else 'chat-unverified','kind':'chat',
        'translation':True if known else None,'review':True if known else None,'system_prompt':True if known else None,
        'json_output':True if known else None,'json_schema':True if known else None,
        'thinking_control':True if known else None,'context':True if known else None,'terminology':True if known else None,
        'batch':True if known else None,'streaming':False,'languages':['en','ja'] if known else [],
        'max_context':40960 if known else None,'parameters':['temperature','top_p','max_tokens'],
        'client_can_send':{'system_role':True,'reference_data':True,'terminology_data':True},
        'evidence':'0.1.2 local qwen3:8b wire trials' if known else 'Chat transport can send these fields; all model-specific translation/review/system/context/term abilities remain unverified.',
        'reasons':{'json_schema':'Unverified for this model; no schema support is claimed.','thinking_control':'No verified provider/model thinking switch.'}}

def require_reviewer(settings):
    if profile(settings)['kind']=='dedicated_translation':raise ValueError('Dedicated translation models cannot be used as JSON reviewers')

def explain(settings):return copy.deepcopy(profile(settings))
