"""Bounded lexical equivalence, never a semantic translation quality claim."""
import re
import unicodedata
from collections import Counter
WORDS=dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split(),range(21)))
WORDS.update(single=1)
def numbers(text,semantic=False):
    text=unicodedata.normalize('NFKC',text)
    if semantic:
        text=re.sub(r'\b('+'|'.join(WORDS)+r')\b',lambda m:str(WORDS[m[0].lower()]),text,flags=re.I)
        text=text.replace('ゼロ','0').replace('零','0')
    return Counter(x.replace(',','') for x in re.findall(r'(?<![A-Za-z])[-+]?\d+(?:[,.]\d+)*',text))
def comparisons(text):
    # Only explicitly recognized local expressions; complex logic stays unverified.
    text=unicodedata.normalize('NFKC',text)
    pairs=[]
    for op,n in re.findall(r'(>=|<=|!=|==|>|<)\s*(\d+(?:\.\d+)?)',text):pairs.append((op,n))
    for n,word in re.findall(r'(\d+(?:\.\d+)?)\s*(以上|以下|未満|超)',text):pairs.append(({'以上':'>=','以下':'<=','未満':'<','超':'>'}[word],n))
    for word,n in re.findall(r'\b(at least|at most|less than|more than)\s+(\d+(?:\.\d+)?)',text,re.I):pairs.append(({'at least':'>=','at most':'<=','less than':'<','more than':'>'}[word.lower()],n))
    return Counter(pairs)
def tag_scope_changed(source,target):
    # Structural boundary occupancy only. Cannot prove semantic span alignment.
    def spans(text):
        chunks=re.split(r'(</?[A-Za-z][^>]*>)',text)
        return tuple(bool(s.strip()) for s in chunks[::2])
    return spans(source)!=spans(target)
