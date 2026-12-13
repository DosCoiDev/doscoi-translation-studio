"""Local extraction, validation and pilot tooling. Python 3.11+, stdlib only.

Never executes game text. BSL is parsed into command-specific byte spans.
The positional TXT 165 story inventory is advisory until a full schema is proved.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from .numeric_validator import protection_errors
from .layout import smoke_script

ROOT = Path(__file__).resolve().parent
SCALAR = set('healthname metaname statusname equipname effectsname skillsname resistname upgradename abilitiesname partyname pointsname moneyname chaptername respectname infoname nullname minigame1name minigame2name minigame3name msg msgall name desc mapname'.split())
INDEXED = set('skillname skilldesc damagename factionname effectname effectdesc abilityname abilitydesc objective objectivedesc tip choice'.split())
WINDOWS = set('window altwin leftwin silentwin editwin inputwin'.split())
LINKED = set('name mapname skillname damagename factionname effectname abilityname'.split())
SENTINELS = {'none', '(none)', 'response', 'null'}
COMMAND = re.compile(rb'^[ \t]*([A-Za-z][A-Za-z0-9_]*)([=<>])')
CONTROL = re.compile(r'/v\d{3}|/[rnm]|\\[nrt]|\{[^{}]+\}|%[0-9.$+-]*[sdif]|"|\((?:Done|Cancel|Back|Continue)\)|(?<![A-Za-z])\d+(?:\.\d+)?', re.I)
WORD = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def dump(path, value):
    path=Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n', encoding='utf-8')
    temporary.replace(path)

def jsonl(path, records):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.tmp')
    with temporary.open('w',encoding='utf-8',newline='\n') as f:
        for record in records:f.write(json.dumps(record,ensure_ascii=False)+'\n')
    temporary.replace(path)

def load_records(path):
    result=[];ids=set()
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if not line.strip():continue
        row=json.loads(line)
        if row['id'] in ids:raise ValueError('Duplicate ID: '+row['id'])
        ids.add(row['id']);result.append(row)
    return result

def fields(line: bytes):
    """BSL treats only the documented leading commas as syntax, not prose commas.
    Quotes are literal game text; a leading grave accent denotes a comment.
    Returns (command, field index, start byte, end byte).
    """
    if line.lstrip().startswith(b'`'):return []
    m=COMMAND.match(line)
    if not m or m[2]!=b'=':return []
    cmd=m[1].decode('ascii').lower();start=m.end();end=len(line.rstrip(b'\r\n'))
    if cmd in SCALAR:return [(cmd,0,start,end)]
    if cmd in INDEXED or cmd in WINDOWS:
        comma=line.find(b',',start,end)
        if comma<0:raise ValueError('Missing first argument separator: '+repr(line[:100]))
        if cmd in INDEXED and not re.fullmatch(rb'\d+',line[start:comma].strip()):
            raise ValueError('Invalid indexed text command: '+repr(line[:100]))
        if cmd in WINDOWS:return [(cmd,0,start,comma),(cmd,1,comma+1,end)]
        return [(cmd,1,comma+1,end)]
    return []

def parse_bsl(path, relative, diagnostics=None):
    data=path.read_bytes();lines=data.splitlines(keepends=True);offset=0;occurrence=Counter();out=[]
    decoded=[line.decode('cp1252').rstrip('\r\n') for line in lines]
    file_hash=sha(data)
    for index,line in enumerate(lines):
        try: spans=fields(line)
        except ValueError as error:
            if diagnostics is None:raise
            diagnostics.append({'path':relative,'line':index+1,'source':decoded[index],'error':str(error),'status':'manual_syntax_review'})
            spans=[]
        for cmd,field,start,end in spans:
            raw=line[start:end];source=raw.decode('cp1252')
            if not source.strip() or source.strip().lower() in SENTINELS:continue
            key=(cmd,field,source);occurrence[key]+=1
            ident=sha((relative+'\0'+cmd+'\0'+str(field)+'\0'+source+'\0'+str(occurrence[key])).encode())[:24]
            title=line[COMMAND.match(line).end():line.find(b',')].decode('cp1252') if cmd in WINDOWS else None
            speaker=title if cmd in WINDOWS and field==1 else (path.parent.name if path.parent.name.lower()!='scripts' else None)
            kind=('window_title' if field==0 else 'dialogue') if cmd in WINDOWS else cmd
            out.append({'id':ident,'path':relative,'line':index+1,'command':cmd,'field':field,'byte_start':offset+start,'byte_end':offset+end,'en':source,'ja':'','speaker':speaker,'kind':kind,'context_before':decoded[max(0,index-2):index],'context_after':decoded[index+1:index+3],'scene':path.stem,'protected':CONTROL.findall(source),'status':'blocked_linked_name' if cmd in LINKED else 'untranslated','requires_reference_update':cmd in LINKED,'source_hash':sha(raw),'file_hash':file_hash,'source_encoding':'cp1252','model':None})
        offset+=len(line)
    return out

def effective_bsl(game: Path, story: str):
    merged={}
    for layer in ('DEFAULT',story):
        base=game/'Assets'/layer
        for part in ('Scripts','Objects'):
            folder=base/part
            if not folder.is_dir():continue
            for p in sorted(folder.rglob('*')):
                if p.is_file() and p.suffix.lower()=='.bsl':
                    key=p.relative_to(base).as_posix().lower()
                    merged[key]=p
    if not merged:raise ValueError('No BSL files found: '+str(game))
    return sorted(merged.values())

def advisory_story(path):
    """Inventory only. Does not promise positional field semantics or rebuild."""
    if not path.exists():return {'available':False,'exact_count':False}
    data=path.read_bytes();lines=data.decode('cp1252').splitlines()
    candidates=[]
    # Numeric/asset lines are not counted as translatable prose. Single-token names
    # are deliberately omitted here; full story schema remains a separate task.
    for n,s in enumerate(lines,1):
        if len(WORD.findall(s))>=2 and ' ' in s and not s.startswith('VERSION '):
            candidates.append({'line':n,'en':s,'status':'blocked_story_schema'})
    return {'available':True,'header':lines[0],'sha256':sha(data),'bytes':len(data),'lines':len(lines),'exact_count':False,'prose_or_multiword_name_candidates':len(candidates),'candidate_english_words':sum(len(WORD.findall(r['en'])) for r in candidates),'candidates':candidates}

def inspect_game(game, out):
    paths=sorted([p for p in game.rglob('*') if p.is_file() and (p.suffix.lower()=='.bsl' or p.parent.name in ('Stories','Docs'))])
    inventory=[{'path':p.relative_to(game).as_posix(),'bytes':p.stat().st_size,'sha256':sha(p.read_bytes())} for p in paths]
    dump(out,{'game':str(game),'generated_utc':datetime.now(timezone.utc).isoformat(),'files':inventory})
    print(f'Inventory: {len(inventory)} files -> {out}')

def extract(game,story,out):
    paths=effective_bsl(game,story);records=[];diagnostics=[]
    for p in paths:records+=parse_bsl(p,p.relative_to(game).as_posix(),diagnostics)
    # Preserve only identical source and context records. Moved/changed records remain
    # pending; never transfer a translation by raw string alone.
    previous={r['id']:r for r in load_records(out)} if out.exists() else {}
    for r in records:
        old=previous.get(r['id'])
        if old and all(old.get(k)==r.get(k) for k in ('source_hash','speaker','scene','context_before','context_after')):
            for k in ('ja','status','model'):r[k]=old.get(k,r[k])
    current_ids={x['id'] for x in records}
    retired=[r for k,r in previous.items() if k not in current_ids]
    if retired:jsonl(out.with_suffix('.retired.jsonl'),retired)
    jsonl(out,records)
    jsonl(out.with_suffix('.syntax_review.jsonl'),diagnostics)
    words=sum(len(WORD.findall(r['en'])) for r in records)
    unique={(r['en'],r['speaker'],r['kind'],r['scene']) for r in records}
    source_files={r['path'] for r in records}
    report={'story':story,'scope':'effective BSL overlay, conservative superset (not proven runtime reachability)','bsl_files_scanned':len(paths),'bsl_files_with_text':len(source_files),'bsl_strings':len(records),'bsl_english_words':words,'bsl_characters':sum(len(r['en']) for r in records),'contextual_unique_entries':len(unique),'linked_name_records':sum(r['requires_reference_update'] for r in records),'by_kind':dict(Counter(r['kind'] for r in records)),'by_layer':dict(Counter(r['path'].split('/')[1] for r in records)),'input_token_estimate':[round(words*1.25),round(words*1.6)],'token_estimate_note':'English source only; excludes repeated prompts/context, output Japanese and reasoning; not measured with model tokenizer','retired_records':len(retired),'syntax_review_lines':len(diagnostics)}
    text=game/'Stuff'/'Story Files Plain Text'/f'{story}.txt'
    advisory=advisory_story(text)
    if 'candidates' in advisory:jsonl(out.with_suffix('.story_candidates.jsonl'),advisory.pop('candidates'))
    report['story_text_advisory']=advisory
    dump(out.with_suffix('.stats.json'),report)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return records

def safe_path(root, relative):
    if not isinstance(relative,str) or '\\' in relative:raise ValueError('Expected POSIX relative path')
    p=(root/relative).resolve()
    if not p.is_relative_to(root.resolve()) or p==root.resolve():raise ValueError('Unsafe path: '+relative)
    return p

def errors_for(row):
    ja=row.get('ja','');errors=[]
    if not isinstance(ja,str):return ['not_string']
    if not ja:return ['empty']
    if any(c in ja for c in ('\r','\n','\x00','`')):errors.append('syntax_control_injection')
    if row.get('field')==0 and row.get('command') in WINDOWS and ',' in ja:errors.append('title_separator')
    errors+=protection_errors(row['en'],ja,row.get('protected',[]),CONTROL)
    if row['en'].startswith('"') and not ja.startswith('"'):errors.append('opening_quote_moved')
    if row['en'].endswith('"') and not ja.endswith('"'):errors.append('closing_quote_moved')
    try:ja.encode('cp932')
    except UnicodeEncodeError:errors.append('not_cp932_encodable')
    if row['en']==ja and WORD.search(CONTROL.sub('',row['en'])):errors.append('unchanged_english_or_intentional_name_review')
    if '\ufffd' in ja:errors.append('replacement_character')
    if row.get('requires_reference_update'):errors.append('linked_name_requires_binding_graph')
    return errors

def rebuild(data,rows,translated=False):
    edits=[];last_end=-1
    for row in sorted(rows,key=lambda r:r['byte_start']):
        a,b=row['byte_start'],row['byte_end']
        if a<last_end or b<a or b>len(data):raise ValueError('Overlapping/invalid spans')
        last_end=b
        original=data[a:b]
        if sha(original)!=row['source_hash'] or original.decode(row['source_encoding'])!=row['en']:raise ValueError('Source drift: '+row['id'])
        if row.get('file_hash')!=sha(data):raise ValueError('Source file hash changed')
        if translated and row.get('ja'):
            errors=errors_for(row)
            if errors:raise ValueError(row['id']+': '+','.join(errors))
            if row.get('status')!='approved':raise ValueError('Translation not approved: '+row['id'])
            edits.append((a,b,row['ja'].encode('cp932')))
        else:edits.append((a,b,original))
    result=data
    for a,b,replacement in reversed(edits):result=result[:a]+replacement+result[b:]
    return result

def roundtrip(game,rows,out):
    groups=defaultdict(list)
    for r in rows:groups[r['path']].append(r)
    checked=[]
    for relative,group in groups.items():
        p=safe_path(game,relative);original=p.read_bytes();rebuilt=rebuild(original,group)
        if rebuilt!=original:raise ValueError('Byte roundtrip failed: '+relative)
        checked.append({'path':relative,'sha256':sha(original),'bytes':len(original),'identical':True})
    dump(out,{'status':'passed','files_with_extracted_spans':len(checked),'files':checked,'note':'Only BSL text span roundtrip. Positional GAM parser not yet implemented.'})
    print(f'Byte-identical BSL roundtrip: {len(checked)} files')

def smoke(game,out,template):
    if out.exists():raise ValueError('Smoke output already exists; use a new directory')
    name='BRIGAND - OAXACA (JA)';assets=out/'Assets'/name
    shutil.copytree(game/'Assets'/'BRIGAND - OAXACA',assets)
    (out/'Stories').mkdir(parents=True)
    shutil.copy2(game/'Stories'/'BRIGAND - OAXACA.gam',out/'Stories'/f'{name}.gam')
    script=smoke_script(template.read_text(encoding='utf-8'))
    (assets/'Scripts'/'chapter0.bsl').write_bytes(script.encode('cp932'))
    dump(out/'manifest.json',{'type':'private_smoke_test','app_id':652410,'steam_build_id':'27019873','game_version':'18.9B','story':name,'encoding':'cp932','layout_columns':48,'layout_max_lines':6,'original_story_sha256':sha((game/'Stories'/'BRIGAND - OAXACA.gam').read_bytes()),'verified_in_game':False,'release_ready':False,'requires_new_game':True})
    print('Private smoke files: '+str(out))

def install(package,game,backup):
    manifest=json.loads((package/'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('app_id')!=652410:raise ValueError('Wrong application manifest')
    name=manifest.get('story')
    if name!='BRIGAND - OAXACA (JA)':raise ValueError('Unsupported story path')
    targets=[f'Assets/{name}',f'Stories/{name}.gam']
    for relative in targets:
        src=safe_path(package,relative)
        if not src.exists() or src.is_symlink():raise ValueError('Missing/unsafe package source: '+relative)
    expected=manifest.get('original_story_sha256')
    if expected and sha((game/'Stories'/'BRIGAND - OAXACA.gam').read_bytes())!=expected:
        raise ValueError('Game story version differs from package source')
    if any(safe_path(game,p).exists() for p in targets):raise ValueError('Existing JA files; refusing overwrite')
    if backup.exists():raise ValueError('Backup path already exists')
    backup.mkdir(parents=True)
    settings=game/'Settings.ini';shutil.copy2(settings,backup/'Settings.ini')
    installed={};created_dirs=[]
    for relative in targets:
        src=safe_path(package,relative);dst=safe_path(game,relative)
        dst.parent.mkdir(parents=True,exist_ok=True)
        if src.is_dir():
            shutil.copytree(src,dst)
            created_dirs.extend(p.relative_to(game).as_posix() for p in [dst,*dst.rglob('*')] if p.is_dir())
        else:shutil.copy2(src,dst)
        for p in ([dst] if dst.is_file() else dst.rglob('*')):
            if p.is_file():installed[p.relative_to(game).as_posix()]=sha(p.read_bytes())
    raw=settings.read_bytes();new=[]
    for s in raw.decode('ascii').splitlines():
        k,sep,v=s.partition('=')
        new.append(k+sep+({'Lang':'japanese','StoryName':'brigand - oaxaca'}.get(k,v)))
    ini=('\r\n'.join(new)+'\r\n').encode('ascii');settings.write_bytes(ini)
    dump(backup/'receipt.json',{'game':str(game.resolve()),'installed':installed,'created_dirs':created_dirs,'settings_after':sha(ini),'settings_before':sha(raw)})
    print('Installed. Backup and receipt: '+str(backup))

def uninstall(game,backup):
    receipt=json.loads((backup/'receipt.json').read_text(encoding='utf-8'))
    if Path(receipt['game']).resolve()!=game.resolve():raise ValueError('Backup belongs to another game')
    # Check every target before any deletion. Edited content is retained.
    for relative,digest in receipt['installed'].items():
        p=safe_path(game,relative)
        if not p.is_file() or sha(p.read_bytes())!=digest:raise ValueError('Installed file changed/missing; restore manually: '+relative)
    settings=game/'Settings.ini'
    if sha(settings.read_bytes())!=receipt['settings_after']:raise ValueError('Settings changed since install; restore manually')
    for relative in receipt['installed']:safe_path(game,relative).unlink()
    folders=sorted({safe_path(game,p) for p in receipt.get('created_dirs',[])}|{p.parent for relative in receipt['installed'] for p in [safe_path(game,relative)]},key=lambda p:len(p.parts),reverse=True)
    for folder in folders:
        if not folder.exists():continue
        while folder!=game and folder.name not in ('Assets','Stories'):
            if list(folder.iterdir()):break
            folder.rmdir();folder=folder.parent
    shutil.copy2(backup/'Settings.ini',settings)
    print('Uninstalled; Settings.ini restored')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['inspect','extract','roundtrip','smoke-test','validate','build','install','uninstall','status','translate','resume'])
    p.add_argument('--game',type=Path);p.add_argument('--story',default='BRIGAND - OAXACA')
    p.add_argument('--catalog',type=Path,default=ROOT/'private'/'oaxaca.jsonl')
    p.add_argument('--out',type=Path);p.add_argument('--package',type=Path);p.add_argument('--backup',type=Path)
    p.add_argument('--base',default='http://127.0.0.1:8081')
    p.add_argument('--policy-root',type=Path,default=ROOT)
    p.add_argument('--verification',type=Path)
    args=p.parse_args()
    try:
        if args.command in ('translate','resume'):
            if not args.out:raise ValueError('--out pilot state directory is required')
            if not args.verification:raise ValueError('--verification for official PLaMo Q4_K_M is required')
            from plamo_translate import run
            result=run(args.catalog,args.out,args.policy_root,args.verification,args.base)
            print(json.dumps(result,ensure_ascii=False,indent=2))
            return 130 if result.get('stopped') else (2 if result.get('failed') else 0)
        if args.command in ('inspect','extract','roundtrip','smoke-test','build','install','uninstall') and not args.game:raise ValueError('--game is required')
        if args.command=='inspect':inspect_game(args.game,args.out or ROOT/'private'/'inventory.json')
        elif args.command=='extract':extract(args.game,args.story,args.catalog)
        elif args.command=='roundtrip':roundtrip(args.game,load_records(args.catalog),args.out or ROOT/'private'/'roundtrip.json')
        elif args.command=='smoke-test':
            if not args.out:raise ValueError('--out is required')
            smoke(args.game,args.out,ROOT/'templates'/'smoke_chapter0.bsl')
        elif args.command=='status':
            rows=load_records(args.catalog)
            print(json.dumps({'records':len(rows),'by_status':dict(Counter(r['status'] for r in rows)),'translated':sum(bool(r.get('ja')) for r in rows),'bulk_gate':'closed'},ensure_ascii=False,indent=2))
        elif args.command=='validate':
            rows=load_records(args.catalog);issues=[{'id':r['id'],'errors':errors_for(r)} for r in rows if errors_for(r)]
            if args.out:jsonl(args.out,issues)
            print(json.dumps({'records':len(rows),'issues':len(issues),'untranslated':sum(not r.get('ja') for r in rows)}))
            return 1 if issues else 0
        elif args.command=='build':
            if not args.out:raise ValueError('--out is required')
            raise ValueError('Release build is gated until full story schema, linked-name graph and in-game rendering pass. Use smoke-test for Phase 3.')
        elif args.command=='install':
            if not args.package or not args.backup:raise ValueError('--package and --backup are required')
            install(args.package,args.game,args.backup)
        elif args.command=='uninstall':
            if not args.backup:raise ValueError('--backup is required')
            uninstall(args.game,args.backup)
    except (ValueError,OSError,KeyError,UnicodeError,json.JSONDecodeError) as e:
        print('ERROR: '+str(e),file=sys.stderr);return 2
    return 0

if __name__=='__main__':raise SystemExit(main())

