"""Mechanical quantity checks, not a semantic translation judge.

Numbers may change word order. Actual game codes may not. Numeric multisets
and recognized number/unit bindings are checked independently; coverage is
deliberately reported rather than claiming complete semantic validation.
"""
import re,unicodedata
from collections import Counter
from decimal import Decimal
VERSION='numeric-v3.0-quantity-equivalence-strict-bounds'
NUMBER=re.compile(r'(?<![A-Za-z])\d+(?:\.\d+)?\Z')
ATOM=re.compile(r'(?<![A-Za-z])\d+(?:\.\d+)?')
WORDS={'zero':0,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10,'eleven':11,'twelve':12,'thirteen':13,'fourteen':14,'fifteen':15,'sixteen':16,'seventeen':17,'eighteen':18,'nineteen':19,'twenty':20,'thirty':30,'forty':40,'fifty':50,'sixty':60,'seventy':70,'eighty':80,'ninety':90}
KANJI='零〇一二三四五六七八九十百千万億兆'
UNITS={'meta':('メタ',),'jink':('ジンク',),'seconds':('秒',),'minutes':('分',),'hours':('時間',),'times':('回',),'rounds':('発',),'coins':('枚',),'creatures':('体','匹','つ'),'health':('体力','HP'),'charisma':('魅力','チャリスマ'),'hardware':('工作','ハードウェア')}
for _key,_english in {'meta':('Meta',),'jink':('jink',),'seconds':('seconds?\\b',),'minutes':('minutes?\\b',),'hours':('hours?\\b',),'times':('times?\\b',),'rounds':('rounds?\\b',),'coins':('coins?\\b',),'health':('health',),'charisma':('Charisma',),'hardware':('Hardware',)}.items():
    # Lexical localization is a separate review. The unit's identity is the
    # same in English and Japanese; an English label is not a quantity swap.
    UNITS[_key]+= _english
EN_UNIT=r'Meta\b|jink\b|seconds?\b|minutes?\b|hours?\b|times?\b|rounds?\b|gold coins?\b|living creatures?\b|points? of health\b|Charisma(?: skill)?\b|Hardware(?: skill)?\b'
VALUE=r'\d+(?:\.\d+)?|'+'|'.join(WORDS)
BIND=re.compile(r'(?<![A-Za-z0-9])('+VALUE+r')\s+('+EN_UNIT+r')',re.I)
CLOCK=re.compile(r'(?<![A-Za-z0-9])(\d{1,2})\s*(am|pm)\b',re.I)
JP_NUMBER=r'(?:[+-]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+|['+KANJI+r'])+)'

def value(s):
    s=unicodedata.normalize('NFKC',s).strip()
    s=s.replace(',', '').replace('−','-')
    if s.startswith(('minus ', 'negative ', 'マイナス')):
        return -value(re.sub(r'^(?:minus |negative |マイナス)', '', s))
    if s.lower() in WORDS:return Decimal(WORDS[s.lower()])
    if re.fullmatch(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)',s):return Decimal(s)
    if s[:1] in ('-','+'):return (-1 if s[0]=='-' else 1)*value(s[1:])
    if re.fullmatch(r'[A-Za-z -]+',s):
        total=section=0
        for word in re.split(r'[ -]+',s.lower()):
            if word=='and':continue
            if word in WORDS:section+=WORDS[word]
            elif word=='hundred':section=(section or 1)*100
            elif word in ('thousand','million','billion'):
                total+=(section or 1)*{'thousand':1000,'million':1000000,'billion':1000000000}[word];section=0
            else:raise ValueError('Unsupported number word')
        return Decimal(total+section)
    for c,scale in (('兆',10**12),('億',10**8),('万',10**4)):
        if c in s:
            left,right=s.split(c,1)
            return value(left or '一')*scale+(value(right) if right else 0)
    digits={c:i for i,c in enumerate('〇一二三四五六七八九')};digits['零']=0
    if not re.search('[十百千]',s):return Decimal(''.join(str(digits[c]) for c in s))
    section=current=Decimal(0)
    for c in re.findall(r'\d+(?:\.\d+)?|['+KANJI+r']',s):
        if c in digits:current=current*10+digits[c]
        elif re.fullmatch(r'\d+(?:\.\d+)?',c):current=value(c)
        else:section+=(current or 1)*{'十':10,'百':100,'千':1000}[c];current=0
    return Decimal(section+current)

def clean(text,control):
    return unicodedata.normalize('NFKC',control.sub(lambda m:' ' if not NUMBER.fullmatch(m.group()) else m.group(),text))

def unit_key(raw):
    raw=raw.lower()
    if 'health' in raw:return 'health'
    if 'coin' in raw:return 'coins'
    if raw.startswith('living creature'):return 'creatures'
    if raw.startswith('charisma'):return 'charisma'
    if raw.startswith('hardware'):return 'hardware'
    return {'second':'seconds','minute':'minutes','hour':'hours','time':'times','round':'rounds'}.get(raw,raw)

def bindings(en):
    found=[]
    for amount,(start,end),kind in quantities(en,'en')[0]:
        m=re.match(r'[\s-]*('+EN_UNIT+r')',en[end:],re.I)
        if m:found.append((amount,unit_key(m[1]),(start,end+m.end())))
    return found

def target_bindings(ja,unit):
    def label(x):
        pattern=re.escape(x) if '\\b' not in x else x
        return '(?<![A-Za-z])'+pattern+'(?![A-Za-z])' if x.isascii() else pattern
    labels='(?:'+'|'.join(label(x) for x in UNITS[unit])+')';found=[]
    # Particles may bind a value to a stat: 27の工作スキル, 27以上の魅力.
    suffix=r'\s*(?:ポイント|点)?\s*(?:(?:以上|以下|超過|超|未満)\s*)?(?:の\s*)?'
    for m in re.finditer('('+JP_NUMBER+')'+suffix+labels,ja,re.I):found.append(value(m[1]))
    if unit in ('meta','jink','health','charisma','hardware'):
            for m in re.finditer(labels+r'[^。！？、,;\d'+KANJI+r']{0,8}('+JP_NUMBER+')',ja,re.I):found.append(value(m[1]))
    return Counter(found)

SCALES=('hundred','thousand','million','billion')
EN_WORD=r'(?:'+ '|'.join(sorted((*WORDS,*SCALES),key=len,reverse=True))+r')'
EN_WORD_NUMBER=re.compile(r'(?<![A-Za-z0-9])(?:minus |negative )?'+EN_WORD+r'(?:(?:[ -]+(?:and[ -]+)?)'+EN_WORD+r')*(?![A-Za-z0-9])',re.I)
DIGIT_NUMBER=re.compile(r'(?<![A-Za-z0-9])(?:[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|[+-]?\.\d+)(?!\d)')
JP_LEXICAL=('一緒','一応','一方','一体','一旦','一切','一向','一生','一度も','一度に','一員','一部','一致','一律','一般','一層','一刻','一種','一瞬','一斉','一見','一連','一杯','一筋','一歩','一役','一概','一同','一挙','一心','一言','一途','一大','万一','万が一','十分な','十分に','充分','万歳','八つ当たり','七面倒','二度と')
JP_COUNTER=r'(?:秒|分(?:間)?|時間|時|日(?:間)?|週(?:間)?|ヶ月|か月|月|年|世紀|回|度|倍|発|枚|個|つ|人|名|匹|体|台|本|冊|袋|箱|滴|錠|粒|棟|軒|隻|機|章|件|種類|番(?:目)?|位|点|ポイント|メートル|キロ|センチ|ミリ|パーセント|%|円|ドル|メタ|ジンク|魅力|工作|体力|チャリスマ|ハードウェア|HP)'
JP_NUMERIC=re.compile(r'(?:マイナス\s*)?'+JP_NUMBER)
MULTIPLIERS={'double':2,'twice':2,'triple':3,'thrice':3,'quadruple':4,'fourfold':4,'fivefold':5,'sixfold':6,'sevenfold':7,'eightfold':8,'ninefold':9,'tenfold':10}

def _mask_spans(text,spans):
    chars=list(text)
    for start,end in spans:chars[start:end]=' '*(end-start)
    return ''.join(chars)

def _identifiers(text):
    """Embedded digits are never standalone quantities; preserve code-shaped IDs.

    Lowercase, interleaved letter/digit words (leet) are lexical words. This is
    structural, not a row/translation exception. Uppercase and edge-digit model
    codes stay exact. Semantic classification of arbitrary names is out of scope.
    """
    spans=[];ids=[]
    for m in re.finditer(r'(?<![A-Za-z0-9])[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*(?![A-Za-z0-9])',text):
        token=m.group()
        if not (re.search('[A-Za-z]',token) and re.search(r'\d',token)):continue
        if re.fullmatch(r'\d+(?:st|nd|rd|th|jink|Meta|seconds?|minutes?|hours?|days?|times?|rounds?|am|pm|HP)|\d+-(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?|times?|rounds?|meter|metre|kilometer|centimeter|millimeter|foot|feet|inch|inches|pound|gram|kilogram|percent)s?',token,re.I):continue
        spans.append(m.span())
        leet=token.casefold().translate(str.maketrans('01345789','oleastbg'))
        if leet in ('noob','newbie','leet','haxor','hacker','pwned','owned'):continue
        if token.islower() and re.search(r'[a-z]\d+[a-z]',token):continue
        ids.append(token.casefold())
    return spans,Counter(ids)

def _english_quantities(text):
    spans,identifiers=_identifiers(text);masked=_mask_spans(text,spans);items=[]
    idioms=list(re.finditer(r'\b(?:a|one) (?:thing|word) or two\b',masked,re.I))
    masked=_mask_spans(masked,[m.span() for m in idioms])
    approximate=list(re.finditer(r'\b(hundreds|thousands|millions|billions)\b',masked,re.I))
    for m in approximate:items.append((value(m[1][:-1]),m.span(),'approximate'))
    masked=_mask_spans(masked,[m.span() for m in approximate])
    # A century and one century have the same year magnitude. No free extra 100.
    centuries=list(re.finditer(r'\b(a|one)\s+century\b',masked,re.I))
    for m in centuries:items.append((Decimal(100),m.span(),'century'))
    masked=_mask_spans(masked,[m.span() for m in centuries])
    for m in DIGIT_NUMBER.finditer(masked):items.append((value(m.group()),m.span(),'digit'))
    for m in EN_WORD_NUMBER.finditer(masked):
        word=m.group().lower();before=masked[max(0,m.start()-18):m.start()];after=masked[m.end():m.end()+25]
        # Pronouns and fixed idioms do not assert a count. Genuine one + noun
        # remains mandatory, including one worker, one coin, one minute.
        explicit_bound=bool(re.search(r'\b(?:least|most|than|over|under|above|below)\s*$',before,re.I))
        temporal_one_day=bool(re.match(r'\s+day\b',after,re.I) and not re.search(r'\b(?:for|within|after|before|per|every|another|only|just|last|first|exactly|over|under|than|least|most)\s*$',before,re.I))
        if word=='one' and not explicit_bound and (temporal_one_day or re.search(r'\b(?:no|any|every|some)\s*$',before,re.I) or re.match(r'\s+(?:another|of\b|at\b|here\b|there\b|now\b|yet\b|again\b|too\b|who\b|that\b|can\b|could\b|would\b|should\b|must\b|has\b|is\b|was\b)',after,re.I) or re.match(r'\s+\w+\s+or\s+(?:the\s+)?other\b',after,re.I) or re.match(r"\s*['’]s\b",after)):
            continue
        # Number-word grammar never crosses a sentence, and 'and' only joins
        # hundreds/scales, not independent 'two and three' quantities.
        if ' and ' in word and not any(s in word for s in SCALES):
            for n in re.finditer(EN_WORD,word,re.I):items.append((value(n.group()),(m.start()+n.start(),m.start()+n.end()),'word'))
        else:items.append((value(word),m.span(),'word'))
    for m in re.finditer(r'\b('+'|'.join(MULTIPLIERS)+r')\b',masked,re.I):
        if re.match(r'\s*[- ](?:agent|cross|crosser|standard|dealer|dealing|meaning|entendre)\b',masked[m.end():],re.I):continue
        items.append((Decimal(MULTIPLIERS[m.group().lower()]),m.span(),'multiplier'))
    return sorted(items,key=lambda q:q[1]),identifiers

def _japanese_quantities(text,century_duration=False,expected_values=()):
    spans,identifiers=_identifiers(text);masked=_mask_spans(text,spans)
    lexical=[m.span() for word in JP_LEXICAL for m in re.finditer(re.escape(word),masked)]
    lexical.extend(m.span() for m in re.finditer(r'十分(?=だ|です|である|だった|だろう)',masked))
    lexical.extend(m.span() for m in re.finditer(r'一つ一つ|ひとつひとつ',masked))
    if Decimal(10) not in expected_values:
        lexical.extend(m.span() for m in re.finditer(r'十分(?!間|後|前|ごと|以上|以下|以内|未満|を超|待)',masked))
    masked=_mask_spans(masked,lexical);items=[]
    for m in re.finditer(r'ナンバー(ワン|ツー|スリー|フォー|ファイブ|シックス|セブン|エイト|ナイン|テン)',masked):
        items.append((Decimal(('ワン','ツー','スリー','フォー','ファイブ','シックス','セブン','エイト','ナイン','テン').index(m[1])+1),m.span(),'word'))
    for m in JP_NUMERIC.finditer(masked):
        token=m.group();after=masked[m.end():];before=masked[:m.start()]
        if not re.search(r'\d',token):
            # Kanji embedded in names/ordinary words are not quantities. A
            # counter, a bound operator or a syntactic delimiter is required.
            if not re.match(r'\s*(?:'+JP_COUNTER+r'|必要|以上|以下|未満|超|より|を超|[。、「」『』!?！？:：,、]|[でだとをがはのもに]|$)',after):continue
        if token.startswith('マイナス'):number=value(token.replace(' ',''))
        else:number=value(token)
        if after.startswith('世紀') and century_duration:number*=100
        kind='approximate' if re.search(r'(?:数|何)\s*$',before) else 'digit' if re.search(r'\d',token) else 'kanji'
        items.append((number,m.span(),kind))
    return items,identifiers

def quantities(text,language,century_duration=False,expected_values=()):
    """Public diagnostic representation; no hidden edits to source/target."""
    return _english_quantities(text) if language=='en' else _japanese_quantities(text,century_duration,expected_values)

def _bound_unit(text,span,language):
    start,end=span
    if language=='en':
        m=re.match(r'[\s-]*('+EN_UNIT+r')',text[end:],re.I)
        return unit_key(m[1]) if m else None
    label_sets=[]
    for unit,aliases in UNITS.items():
        labels='(?:'+'|'.join('(?<![A-Za-z])'+(x if '\\b' in x else re.escape(x))+'(?![A-Za-z])' if x.isascii() else re.escape(x) for x in aliases)+')'
        label_sets.append((unit,labels))
        if re.match(r'\s*(?:ポイント|点)?\s*(?:(?:以上|以下|未満|超過|超)\s*)?(?:の\s*)?'+labels,text[end:],re.I):return unit
    for unit,labels in label_sets:
        if unit in ('meta','jink','health','charisma','hardware') and re.search(labels+r'[^。！？、,;\d'+KANJI+r']{0,8}$',text[max(0,start-30):start],re.I):return unit
    return None

def _bounds(text,items,language,source_units=None):
    found=[]
    en_prefix=[(r'(?:greater than or equal to|at least|no fewer than|not less than|not under|minimum(?: of)?)\s*', '>='),(r'(?:less than or equal to|at most|no more than|not greater than|not over|up to|maximum(?: of)?|within)\s*','<='),(r'(?:more than|greater than|over|above)\s*','>'),(r'(?:less than|fewer than|under|below)\s*','<')]
    for amount,(start,end),kind in items:
        before=text[max(0,start-60):start];after=text[end:end+55];op=None
        if language=='en':
            for pattern,candidate in en_prefix:
                prefix_match=re.search(r'\b'+pattern+r'$',before,re.I)
                if prefix_match:
                    op=candidate
                    if re.search(r'\bnot\s*$',before[:prefix_match.start()],re.I):op={'>=':'<','<=':'>','>':'<=','<':'>='}[op]
                    break
            suffix=re.match(r'\s*(?:[A-Za-z]+\s+){0,3}?or\s+(more|higher|above|less|fewer|lower|below)\b',after,re.I)
            if suffix:op='>=' if suffix[1].lower() in ('more','higher','above') else '<='
        else:
            prefix=re.search(r'(少なくとも|最低(?:でも)?|多くとも|最大(?:でも)?)\s*[、,]?[^。！？;、,\d'+KANJI+r'を]{0,24}$',before)
            if prefix:op='>=' if prefix[1].startswith(('少','最小','最低')) else '<='
            suffix=re.match(r'\s*(?:[ァ-ヶーA-Za-z]{0,10}'+JP_COUNTER+r')?\s*(?:の\s*)?(以上|以下|未満|以内|を超(?:え|す)|超過|超(?!能力)|より(?:も)?(?:多|大|高|長|上|少|小|低|短|下))',after)
            if suffix:
                marker=suffix[1]
                op= '>=' if marker=='以上' else '<=' if marker in ('以下','以内') else '<' if marker=='未満' or re.search('より(?:も)?[少小低短下]',marker) else '>'
                if re.match(r'(?:(?:で|と)?(?:は)?|じゃ)(?:ない|なく|ありません)',after[suffix.end():]):op={'>=':'<','<=':'>','>':'<=','<':'>='}[op]
        if op:
            unit=_bound_unit(text,(start,end),language)
            if source_units is not None and unit not in source_units.get(amount,set()):unit=None
            found.append((amount,op,unit))
    return Counter(found)

def errors(en,ja,control):
    src=clean(en,control);dst=clean(ja,control);found=[]
    source,source_ids=quantities(src,'en')
    target,target_ids=quantities(dst,'ja',any(q[2]=='century' for q in source),tuple(q[0] for q in source))
    if source_ids!=target_ids:found.append('numeric_identifier_changed')
    # Match every clock one-to-one, accepting explicit 12-hour or exact 24-hour
    # representation, without allowing one target clock to satisfy two sources.
    source_clocks=list(CLOCK.finditer(src));target_clocks=list(re.finditer(r'(午前|午後)?\s*('+JP_NUMBER+r')\s*時(?!間)',dst));used=set()
    for m in source_clocks:
        hour=int(m[1]);canonical=hour%12+(12 if m[2].lower()=='pm' else 0);match=None
        for i,q in enumerate(target_clocks):
            if i in used:continue
            n=value(q[2]);qualifier=q[1]
            n24=int(n)%12+(12 if qualifier=='午後' else 0) if qualifier else n
            if n24==canonical and (qualifier is not None or n==0 or n>=13):match=(i,q);break
        source=[item for item in source if not (m.start()<=item[1][0]<m.end())]
        if match:
            i,q=match;used.add(i);target=[item for item in target if not (q.start()<=item[1][0]<q.end())]
        else:found.append('clock_qualifier_or_value_changed')
    expected=Counter(q[0] for q in source if q[2]!='approximate');actual=Counter(q[0] for q in target if q[2]!='approximate')
    if Counter(q[0] for q in source if q[2]=='approximate')!=Counter(q[0] for q in target if q[2]=='approximate'):found.append('numeric_approximation_changed')
    optional=Counter()
    # Article counts and distributive counts are grammatical, bounded additions.
    # They never permit inventing a value other than 1 (or 2 for 'both').
    if re.search(r'\bboth\b',src,re.I):optional[Decimal(2)]+=len(re.findall(r'\bboth\b',src,re.I))
    if re.search(r'\bper\s+\w+',src,re.I):
        optional[Decimal(1)]+=len(re.findall(r'(?:1|一)\s*'+JP_COUNTER+r'(?:につき|あたり|当たり|ごと)',dst))
    if re.search(r'\b(?:a|an)\s+\w+',src,re.I):
        optional[Decimal(1)]+=len(re.findall(r'\b(?:a|an)\s+\w+',src,re.I))
    optional[Decimal(1)]+=len(re.findall(r'\b(?:no|any|every|some|the|which|only|for|as)\s+one\b|\bone\s+(?:another|of\b|at\b|here\b|there\b|now\b|who\b|that\b|can\b|could\b|would\b|should\b|must\b|has\b|is\b|was\b)|\balone\b',src,re.I))
    idiomatic_twos=len(re.findall(r'\b(?:a|one) (?:thing|word) or two\b',src,re.I))
    optional[Decimal(1)]+=idiomatic_twos;optional[Decimal(2)]+=idiomatic_twos
    optional[Decimal(1)]+=len(re.findall(r'\b(?:most|best|first|top|greatest)\b',src,re.I))
    if expected-actual:found.append('numeric_values_missing_or_changed')
    if actual-expected-optional:found.append('unexpected_numeric_values')
    # Membership is insufficient when a unit occurs twice. Compare multiplicity.
    for unit in UNITS:
        required=Counter(amount for amount,key,_ in bindings(src) if key==unit)
        if required-target_bindings(dst,unit):found.append('numeric_unit_binding_changed:'+unit)
    source_units={q[0]:set() for q in source}
    for q in source:source_units[q[0]].add(_bound_unit(src,q[1],'en'))
    if _bounds(src,source,'en')!=_bounds(dst,target,'ja',source_units):found.append('numeric_comparison_boundary_changed')
    return sorted(set(found))

def protection_errors(en,ja,protected,control):
    actual=control.findall(ja);expected=protected
    nonnumeric=lambda tokens:[s for s in tokens if not NUMBER.fullmatch(s)]
    found=[]
    if nonnumeric(actual)!=nonnumeric(expected):found.append('protected_tokens_changed')
    found+=errors(en,ja,control)
    # Preserve quote placement relative to every actual control boundary,
    # including quotes inside narration, rather than just the two ends.
    def shape(text):
        out=[];offset=0
        for m in re.finditer(r'/r|"',text):
            out.extend(('text',) if text[offset:m.start()].strip() else ())
            out.append(m.group());offset=m.end()
        if text[offset:].strip():out.append('text')
        return out
    if shape(en)!=shape(ja):found.append('control_text_boundaries_changed')
    if re.search(r'__(?:P\d+|G[A-Z]+)__',ja):found.append('unresolved_placeholder')
    return sorted(set(found))
