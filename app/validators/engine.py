from __future__ import annotations

from collections import Counter
import re
import unicodedata
from pathlib import Path
from app.validators.regex_runner import safe_search
from app.core.terminology import lookup

SEVERITIES = {"INFO": 0, "WARNING": 1, "ERROR": 2, "CRITICAL": 3}
PLACEHOLDER = r"\{\{[^{}]+\}\}|\{[^{}]+\}|\$\{[^{}]+\}|%(?:\([^)]+\))?[-+0-9.$]*[sdif]|%\d+"
RULES = {"empty": "Missing/empty translation", "placeholders": "Placeholder preservation",
         'comparisons':'Comparison operators (strict / recognized equivalent expressions)',
         'tag_text':'Untranslated text inside tags (heuristic)',
         'units':'Recognized generic unit/value bindings',
         'quantities':'Quantity / unit / comparison bindings (numeric Validator v3)',
         'source_syntax':'Exact protected source syntax, including real line/control characters',
         "tags": "HTML/XML tag preservation", "controls": "Control characters",
         "escapes": "Escape sequences", "numbers": "Numeric values",
         "unchanged": "Untranslated source (heuristic)", "length": "Character limits",
         "lines": "Line limits / newline policy", "terminology": "Glossary and spelling",
         "json": "JSON structure and keys (for JSON text segments)", "ids": "Translation ID integrity (always enforced by transport)"}
PLUGINS = {}


def register_validator(name, title, function):
    if name in RULES:
        raise ValueError("Validator name already registered")
    RULES[name] = title
    PLUGINS[name] = function


def issue(rule, message, severity="ERROR", category="structural",expected=None,actual=None,target='translation'):
    return {"rule": rule, "severity": severity, "category": category, "message": message,
            'expected':expected,'actual':actual,'target':target}


def blocking(issues):
    return any(SEVERITIES[i["severity"]] >= 2 for i in issues)

def validation_state(config,issues):
    if blocking(issues):return 'FAILED'
    settings=config['validators']
    active=set(settings['enabled'])-{'ids'}
    return 'PASSED' if active or any(r.get('enabled',True) for r in settings['custom']) or config.get('adapter')=='brigand' else 'UNCHECKED'


def validate(row, translation, config):
    source = row["source"]
    settings = config["validators"]
    enabled = set(settings["enabled"])
    result = []
    if not isinstance(translation, str):
        return [issue("type", "Translation must be a string", "CRITICAL")]
    if 'source_syntax' in enabled:
        from app.core.protocol import SYNTAX
        if Counter(SYNTAX.findall(source))!=Counter(SYNTAX.findall(translation)):
            result.append(issue('source_syntax','Protected source syntax differs','ERROR',expected=SYNTAX.findall(source),actual=SYNTAX.findall(translation)))
    if "empty" in enabled and source.strip() and not translation.strip():
        result.append(issue("empty", "Translation is empty"))
    if re.search(r'__DC_[0-9a-f]{8}_\d+__',translation):
        result.append(issue('protection','Unresolved or foreign protection marker in translation','ERROR'))
    if 'comparisons' in enabled:
        from app.validators.equivalence import comparisons
        comparison_source=re.sub(r'</?[A-Za-z][^>]*>','',source)
        comparison_target=re.sub(r'</?[A-Za-z][^>]*>','',translation)
        if settings.get('comparison_mode','strict')=='equivalent':
            expected,actual=comparisons(comparison_source),comparisons(comparison_target)
        else:
            expected,actual=Counter(re.findall(r'>=|<=|!=|==|(?<![<=>])[<>](?![=>])',comparison_source)),Counter(re.findall(r'>=|<=|!=|==|(?<![<=>])[<>](?![=>])',comparison_target))
        if expected!=actual:result.append(issue('comparisons','Comparison expressions differ',expected=str(expected),actual=str(actual)))
    if Path(row.get('path','')).suffix.lower() in {'.txt','.md'} and config.get('adapter')=='generic' and ('\n' in translation or '\r' in translation):
        result.append(issue('output_format','A TXT source line cannot expand into multiple physical output lines','ERROR'))
    patterns = {"placeholders": PLACEHOLDER, "tags": r"</?[A-Za-z][^>]*>|<!--.*?-->",
                "controls": r"[\x00-\x08\x0b\x0c\x0e-\x1f]",
                "escapes": r"\\(?:[nrt\\\"]|u[0-9a-fA-F]{4})"}
    for rule, pattern in patterns.items():
        if rule in enabled and Counter(re.findall(pattern, source)) != Counter(re.findall(pattern, translation)):
            result.append(issue(rule, f"{rule}: protected tokens differ",expected=re.findall(pattern,source),actual=re.findall(pattern,translation)))
    if "tags" in enabled and re.findall(patterns["tags"], source) != re.findall(patterns["tags"], translation):
        result.append(issue("tags", "Tag order/nesting differs"))
    if 'tags' in enabled and settings.get('tag_scope',False):
        from app.validators.equivalence import tag_scope_changed
        if tag_scope_changed(source,translation):result.append(issue('tags','Tag boundary occupancy changed; inspect decoration scope','WARNING','heuristic'))
    if 'tag_text' in enabled:
        for text in re.findall(r'>([^<>]+)<',source):
            if re.search(r'[A-Za-z]{3}',text) and text.strip() in translation:
                result.append(issue('tag_text','Source text inside tags remains; intentional names need human judgement','WARNING','heuristic',actual=text.strip()))
    if "numbers" in enabled and config.get("adapter") != "brigand":
        # General numeric preservation deliberately avoids Brigand's domain units.
        number = r"(?<![A-Za-z])[-+]?\d+(?:[,.]\d+)*"
        normalize = lambda s: unicodedata.normalize("NFKC", re.sub(PLACEHOLDER, "", s))
        from app.validators.equivalence import numbers
        if numbers(normalize(source),settings.get('number_mode')=='equivalent') != numbers(normalize(translation),settings.get('number_mode')=='equivalent'):
            result.append(issue("numbers", "Numeric values differ (digit-based general validator)",expected=re.findall(number,normalize(source)),actual=re.findall(number,normalize(translation))))
    if "unchanged" in enabled and source.strip() == translation.strip() and re.search(r"[A-Za-z]{3}", source):
        result.append(issue("unchanged", "Source unchanged; intentional names need human judgement", "WARNING", "heuristic"))
    if 'quantities' in enabled and config.get('adapter')!='brigand':
        from app.vendor.brigand.numeric_validator import errors as quantity_errors
        from app.validators.quantity_support import errors as general_unit_errors
        control=re.compile(PLACEHOLDER+r'|</?[A-Za-z][^>]*>|\\[nrt]')
        for code in sorted(set(quantity_errors(source,translation,control)+general_unit_errors(source,translation))):
            result.append(issue('quantities',code,'ERROR','quantities',expected='source quantity/unit/comparison relationship',actual=translation))
    if 'units' in enabled and config.get('adapter')!='brigand':
        from app.validators.quantity_support import errors as general_unit_errors
        for code in general_unit_errors(source,translation):result.append(issue('units',code,'ERROR','quantities'))
    if "length" in enabled:
        low, high = settings["min_chars"], settings["max_chars"]
        if (low and len(translation) < low) or (high and len(translation) > high):
            result.append(issue("length", f"Length {len(translation)} outside {low}..{high or '∞'}",
                                expected={'minimum':low,'maximum':high or None},actual=len(translation)))
    if "lines" in enabled:
        if settings["max_lines"] and len(translation.splitlines()) > settings["max_lines"]:
            result.append(issue("lines", "Maximum line count exceeded"))
        if settings["preserve_newlines"] and source.count("\n") != translation.count("\n"):
            result.append(issue("lines", "Newline count changed"))
    if "terminology" in enabled:
        for hit in lookup(config,row,row.get('references')):
            if not hit['applicable']:continue
            term,target,category=hit.get('source',''),hit['target'],hit['category']
            if category in {'Mandatory','Preferred'} and target not in translation:
                result.append(issue('terminology',f'{category}: {term} → {target}',
                    hit.get('severity','ERROR' if category=='Mandatory' else 'WARNING'),'terminology',expected=target,actual=translation))
            if category=='Forbidden' and target in translation:
                result.append(issue('terminology',f'Forbidden rendering: {target}',hit.get('severity','ERROR'),'terminology',expected='absent',actual=target))
        for term in settings["forbidden"]:
            if term and term in translation:
                result.append(issue("terminology", f"Forbidden term: {term}", category="terminology"))
        for term in settings["proper_names"]:
            if term in source and term not in translation:
                result.append(issue("terminology", f"Proper name missing: {term}", category="terminology"))
        for preferred, variants in settings["variants"].items():
            if any(v and v in translation for v in variants):
                result.append(issue("terminology", f"Use preferred spelling: {preferred}", "WARNING", "terminology"))
    if "json" in enabled and source.lstrip().startswith(("{", "[")):
        import json
        def structure(obj):
            if isinstance(obj, dict):
                return {k: structure(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [structure(v) for v in obj]
            return type(obj).__name__
        try:
            if structure(json.loads(source)) != structure(json.loads(translation)):
                result.append(issue("json", "JSON structure, keys or types changed"))
        except ValueError:
            result.append(issue("json", "Invalid JSON"))
    for rule in settings["custom"]:
        if not rule.get("enabled", True):
            continue
        kind, value = rule["kind"], rule.get("value", "")
        if rule.get('source_pattern') and kind!='source_target' and not safe_search(rule['source_pattern'],source):continue
        target=rule.get('target','translation')
        if target not in {'source','translation'}:raise ValueError('Custom target must be source or translation')
        test_text=source if target=='source' else translation
        ok = True
        if kind == "required":
            ok = value in test_text
        elif kind == "forbidden":
            ok = value not in test_text
        elif kind in {"regex", "source_target"}:
            if len(test_text) > 100000 or len(source) > 100000:
                result.append(issue("custom", "Input too long for custom regex", "ERROR"))
                continue
            try:
                if kind == "source_target":
                    ok = not safe_search(rule["source_pattern"], source) or safe_search(value, test_text)
                else:
                    ok = safe_search(value, test_text)
            except re.error as exc:
                raise ValueError(f"Invalid custom regex: {exc}") from exc
            except ValueError as exc:
                result.append(issue("custom", str(exc), "ERROR"))
                continue
        elif kind == "min_length":
            ok = len(test_text) >= int(value)
        elif kind == "max_length":
            ok = len(test_text) <= int(value)
        else:
            raise ValueError(f"Unknown custom rule kind: {kind}")
        severity = rule.get("severity", "ERROR")
        if severity not in SEVERITIES:
            raise ValueError("Invalid custom severity")
        if not ok:
            result.append(issue("custom", rule.get("message", f"Custom rule failed: {kind}"), severity,expected=rule.get('name',kind),actual=test_text))
    if config.get("adapter") == "brigand":
        from app.vendor.brigand.brigand_jp import errors_for
        from app.vendor.brigand import layout
        # Domain protections cannot be disabled by a general-purpose preset.
        result.extend(issue("brigand", code, "ERROR", "adapter")
                      for code in errors_for({**row["legacy"], "ja": translation}))
        game = row["legacy"]
        if (game["kind"] == "dialogue" or game["kind"] == "desc") and len(layout.pages(translation)) > 1:
            result.append(issue("brigand_layout", "More than one 48-column/6-line page; manual binding/layout required", "ERROR", "adapter"))
    for name, function in PLUGINS.items():
        if name in enabled:
            result.extend(function(row, translation, config))
    for item in result:
        severity=settings.get('severities',{}).get(item['rule'])
        if severity and item['rule'] not in {'brigand','brigand_layout','protection','output_format'}:
            if severity not in SEVERITIES:raise ValueError('Invalid rule severity')
            item['severity']=severity
        if item.get('expected') is None:item['expected']='rule satisfied: '+item['message']
        if item.get('actual') is None:item['actual']=translation
        item['target']=row.get('id','translation')
    return result
