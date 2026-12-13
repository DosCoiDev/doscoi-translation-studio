"""An observable fixed pipeline; no hidden fallback or quality guarantees."""
def execution_plan(project):
    d=project.data;v=d['validators'];r=d['reviewer'];e=d['engine']
    active=bool(set(v['enabled'])-{'ids'} or any(x.get('enabled',True) for x in v['custom']) or d['adapter']=='brigand')
    from app.backends.registry import specification
    native=bool(specification(e['backend']).get('prepare'))
    mode=e.get('plamo',{}).get('mode') if native else 'chat'
    return [
      {'stage':'RAG','enabled':d['rag']['enabled'],'reason':'Selected active documents, top-k and threshold' if d['rag']['enabled'] else 'Disabled by user',
       'delivery':('retrieval/check only; not sent as native semantic context' if mode in {'native','external','terminology'} else 'Separate reference evidence fields')},
      {'stage':'Terminology','enabled':d['terminology']['enabled'],'reason':'Source lookup independent from RAG' if d['terminology']['enabled'] else 'Disabled by user'},
      {'stage':'Translation','enabled':True,'backend':e['backend'],'model':e['model'],'reason':'Explicit selection; no fallback'},
      {'stage':'Quality validation','enabled':active,'reason':'Selected rules only' if active else 'No quality rules; result is UNCHECKED'},
      {'stage':'Reviewer','enabled':r['backend'] not in {'disabled','manual'} and r['mode']!='none','backend':r['backend'],'mode':r['mode'],
       'reason':'Offline JSON exchange; no automatic transmission' if r['backend']=='Codex CLI (JSON)' else 'User selected reviewer and scope'},
      {'stage':'Human approval','enabled':True,'reason':'Separate explicit user action; never granted by AI'},
      {'stage':'Integrity','enabled':True,'reason':'ID/hash/response/project/source/output/external-transfer checks remain mandatory'}]
