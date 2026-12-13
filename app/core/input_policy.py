"""Explicit evaluation-only asset conventions used by the supplied test sets."""
from pathlib import Path
import json,re,xml.etree.ElementTree as ET

MAX_TEXT_BYTES=64*1024*1024
MAX_CONFIG_BYTES=8*1024*1024
MAX_PDF_BYTES=128*1024*1024
MAX_STRUCTURE_NODES=200000
MAX_STRUCTURE_DEPTH=128

def read_limited(path,limit=None):
    limit=MAX_TEXT_BYTES if limit is None else limit
    with Path(path).open('rb') as stream:raw=stream.read(limit+1)
    if len(raw)>limit:raise ValueError('Input size limit exceeded')
    return raw

def read_text(path,limit=None):return read_limited(path,limit).decode('utf-8-sig')

def project_document(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size>MAX_CONFIG_BYTES:return None
    try:
        value=json.loads(read_text(path,MAX_CONFIG_BYTES))
        return value if isinstance(value,dict) and value.get('schema_version')==1 and 'engine' in value and 'inputs' in value else None
    except (ValueError,UnicodeError,RecursionError):return None

def reject_foreign_project(path,project_id):
    value=project_document(path)
    if value is not None and value.get('project_id','')!=project_id:raise ValueError('Cannot overwrite another project settings file')

def xml_root(text):
    # Declarations inside comments/CDATA are literal text, not DTD instructions.
    markup=re.sub(r'<!--.*?-->|<!\[CDATA\[.*?\]\]>', '',text,flags=re.S)
    if re.search(r'<!\s*(DOCTYPE|ENTITY)\b',markup,re.I):raise ValueError('XML DTD/DOCTYPE and entity declarations are not supported')
    parser=ET.XMLPullParser(events=('start','end'));root=None;nodes=0;depth=0
    for offset in range(0,len(text),65536):
        parser.feed(text[offset:offset+65536])
        for event,element in parser.read_events():
            if event=='start':
                if root is None:root=element
                nodes+=1;depth+=1
                if nodes>MAX_STRUCTURE_NODES or depth>MAX_STRUCTURE_DEPTH:raise ValueError('XML structure node limit or depth limit exceeded')
            else:depth-=1
    parser.close()
    return root

def evaluation_only(path):
    name=Path(path).name.casefold()
    return name.startswith('evaluation-only-') or name in {'04_expected_ja.txt','04_expected_ja.json','05_bad_ja.json','06_expected_issues.json'}
