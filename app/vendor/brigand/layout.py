"""Conservative display layout, separate from translation and source parsing.

These limits are a tested smoke profile, not universal font metrics. Additional
breaks are generated layout, not LLM changes to the protected source text.
"""
import re
import unicodedata

TOKEN=re.compile(r'/v\d{3}|/[nm]|.',re.DOTALL)
CLOSE=set('、。，．？！：；）］｝〉》」』】ー')
OPEN=set('（［｛〈《「『【')

def width(token):
    if re.fullmatch(r'/v\d{3}|/[nm]',token):return 12
    return sum(0 if unicodedata.combining(c) else (2 if unicodedata.east_asian_width(c) in 'FWA' else 1) for c in token)

def wrap(text,columns=48):
    if columns<14:raise ValueError('Display width too small')
    lines=[]
    for paragraph in text.split('/r'):
        line=[]
        for token in TOKEN.findall(paragraph):
            if sum(map(width,line))+width(token)>columns:
                carry=[]
                if token in CLOSE or (line and line[-1] in OPEN):carry=[line.pop()]
                lines.append(''.join(line));line=carry
            line.append(token)
        lines.append(''.join(line))
    return lines

def pages(text,columns=48,max_lines=6):
    if max_lines<1:raise ValueError('Page must contain at least one line')
    lines=wrap(text,columns)
    result=[]
    for n in range(0,len(lines),max_lines):
        chunk=lines[n:n+max_lines]
        # An empty line at a page boundary has no visual purpose. In the engine,
        # trailing /r is printed literally, so never emit boundary-only controls.
        while chunk and not chunk[0]:chunk.pop(0)
        while chunk and not chunk[-1]:chunk.pop()
        if chunk:result.append('/r'.join(chunk))
    return result or ['']

def smoke_script(text):
    """Layout only the controlled smoke template; not arbitrary game scripts."""
    result=[]
    for line in text.splitlines():
        if line.startswith('window='):
            title,body=line[7:].split(',',1)
            chunks=pages(body)
            for n,chunk in enumerate(chunks):
                if n:result.append('choice=1,次へ (Done)')
                label=f'{title} {n+1}/{len(chunks)}' if len(chunks)>1 else title
                result.append('window='+label+','+chunk)
        else:result.append(line)
    return '\r\n'.join(result)+'\r\n'
