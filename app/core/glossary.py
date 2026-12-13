from pathlib import Path


def load_tsv(path):
    result = {}
    for number, raw in enumerate(Path(path).read_text(encoding='utf-8-sig').splitlines(),1):
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        if '\t' not in raw:
            raise ValueError(f'Glossary line {number} requires a source/target TAB separator')
        source,target = (p.strip() for p in raw.split('\t',1))
        if not source or not target or '\t' in target:
            raise ValueError(f'Invalid glossary line {number}')
        if source in result and result[source]!=target:
            raise ValueError(f'Conflicting glossary term at line {number}')
        result[source]=target
    return result
