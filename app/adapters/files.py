from __future__ import annotations

import copy
import csv
import io
import json
import os,stat
from pathlib import Path
import xml.etree.ElementTree as ET

from app.core.config import digest, file_digest,write_bytes
from app.core import input_policy

SUPPORTED = {".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml"}


def source_files(project):
    from app.core.input_policy import evaluation_only
    data = project.data
    files = [project.resolve(p) for p in data["inputs"]]
    if any(evaluation_only(p) for p in files):raise ValueError('Evaluation-only assets cannot be translation targets')
    references={project.resolve(d['path']) for d in data['rag']['documents']}
    if any(p in references for p in files):raise ValueError('A reference document cannot also be a translation target')
    formats = {"auto": SUPPORTED, "TXT": {".txt", ".md"}, "CSV": {".csv"}, "JSON": {".json"},
               "XML": {".xml"}, "YAML": {".yaml", ".yml"}, "Brigand BSL": {".bsl"}}
    if data["format"] not in formats:
        raise ValueError("Unsupported configured file format")
    allowed = {".bsl"} if data["adapter"] == "brigand" else formats[data["format"]]
    if any(p.suffix.lower() not in allowed for p in files):
        raise ValueError("A selected file does not match the configured format/adapter")
    if data["input_folder"]:
        folder = project.resolve(data["input_folder"])
        out = project.resolve(data["output_folder"])
        state = project.state
        suffixes = allowed
        count=0
        for current,dirs,names in os.walk(folder,followlinks=False):
            count+=1
            if count>10000:raise ValueError('Input folder directory limit exceeded')
            kept=[]
            for name in dirs:
                candidate=Path(current)/name;info=candidate.lstat()
                linked=candidate.is_symlink() or bool(getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400))
                if linked:continue
                resolved=candidate.resolve()
                if not linked and name not in {'.git','.venv','__pycache__','.pytest_cache'} and not resolved.is_relative_to(out) and not resolved.is_relative_to(state):kept.append(name)
            dirs[:]=kept
            for name in names:
                p=Path(current)/name;info=p.lstat()
                if p.is_symlink() or bool(getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400)):continue
                resolved=p.resolve()
                if p.is_file() and p.suffix.lower() in suffixes and resolved.is_relative_to(folder) and resolved!=project.path and not evaluation_only(p) and resolved not in references and not resolved.is_relative_to(out) and not resolved.is_relative_to(state):
                    files.append(resolved)
                    if len(files)>10000:raise ValueError('Input file count limit exceeded')
    files = sorted(set(p.resolve() for p in files))
    if not files:
        raise ValueError("No source files selected")
    if any(not p.is_file() for p in files):
        raise ValueError("A source file is missing")
    if project.path in files:
        raise ValueError("Project settings cannot be a translation source")
    if any(project.state == p or project.state.is_relative_to(p) for p in files):
        raise ValueError("State directory conflicts with a source")
    return files


def leaves(obj, path=()):
    nodes=0;ancestors=set()
    def walk(value,location):
        nonlocal nodes
        nodes+=1
        if nodes>input_policy.MAX_STRUCTURE_NODES:raise ValueError('Structured input node limit exceeded')
        if len(location)>input_policy.MAX_STRUCTURE_DEPTH:raise ValueError('Structured input depth limit exceeded')
        if isinstance(value,str):
            if value.strip():yield list(location),value
        elif isinstance(value,(dict,list)):
            ident=id(value)
            if ident in ancestors:raise ValueError('Cyclic YAML/input containers are not supported')
            ancestors.add(ident)
            try:
                pairs=value.items() if isinstance(value,dict) else enumerate(value)
                for key,item in pairs:
                    if isinstance(value,dict) and str(key).lower() in {'id','key','translation_id','url','path','code'}:continue
                    yield from walk(item,(*location,key))
            finally:ancestors.remove(ident)
    yield from walk(obj,path)


def assign(obj, path, value):
    if not path:
        return value
    current = obj
    for part in path[:-1]:
        current = current[part]
    current[path[-1]] = value
    return obj


class GenericAdapter:
    name = "generic"

    def extract(self, project):
        rows = []
        for path in source_files(project):
            suffix = path.suffix.lower()
            raw=input_policy.read_text(path)
            items = []
            if suffix in {".txt", ".md"}:
                items = [([i], text.rstrip("\r\n")) for i, text in enumerate(raw.splitlines(keepends=True))
                         if text.strip()]
            elif suffix == ".json":
                items = list(leaves(json.loads(raw)))
            elif suffix in {".yaml", ".yml"}:
                import yaml
                items = list(leaves(yaml.safe_load(raw)))
            elif suffix == ".csv":
                table = list(csv.reader(io.StringIO(raw)))
                if table:
                    skip = {i for i, value in enumerate(table[0]) if value.lower() in {"id", "key", "translation_id"}}
                    items = [([r, c], value) for r, row in enumerate(table[1:], 1)
                             for c, value in enumerate(row) if c not in skip and value.strip() and not value.isnumeric()]
            elif suffix == ".xml":
                root = input_policy.xml_root(raw)
                items = [([i, field], getattr(el, field)) for i, el in enumerate(root.iter())
                         for field in ("text", "tail") if getattr(el, field) and getattr(el, field).strip()]
            else:
                raise ValueError(f"Unsupported source format: {suffix}; PO requires a future adapter")
            sha = file_digest(path)
            for index, (location, text) in enumerate(items):
                rows.append({"id": digest([str(path), location])[:24], "source": text,
                             "path": str(path), "location": location, "file_sha256": sha,
                             "context_before": [x[1] for x in items[max(0, index - 2):index]],
                             "context_after": [x[1] for x in items[index + 1:index + 3]]})
        return rows

    def render(self, path, rows, translations):
        suffix = path.suffix.lower()
        raw=input_policy.read_text(path)
        active = [(r["location"], translations[r["id"]]) for r in rows if r["id"] in translations]
        if suffix in {".txt", ".md"}:
            lines = raw.splitlines(keepends=True)
            for location, text in active:
                if '\n' in text or '\r' in text:
                    raise ValueError('Line-oriented TXT output cannot introduce physical newlines')
                original = lines[location[0]]
                ending = "\r\n" if original.endswith("\r\n") else "\n" if original.endswith("\n") else "\r" if original.endswith('\r') else ""
                lines[location[0]] = text + ending
            with path.open('rb') as stream:prefix=b'\xef\xbb\xbf' if stream.read(3)==b'\xef\xbb\xbf' else b''
            return prefix+"".join(lines).encode("utf-8")
        if suffix in {".json", ".yaml", ".yml"}:
            if suffix == ".json":
                obj = json.loads(raw)
            else:
                import yaml
                obj = yaml.safe_load(raw)
            for location, text in active:
                obj = assign(obj, location, text)
            return (json.dumps(obj, ensure_ascii=False, indent=2) if suffix == ".json"
                    else yaml.safe_dump(obj, allow_unicode=True, sort_keys=False)).encode("utf-8")
        if suffix == ".csv":
            table = list(csv.reader(io.StringIO(raw)))
            for (r, c), text in active:
                table[r][c] = text
            stream = io.StringIO(newline="")
            csv.writer(stream).writerows(table)
            return stream.getvalue().encode("utf-8-sig")
        if suffix == ".xml":
            root = input_policy.xml_root(raw)
            elements = list(root.iter())
            for (i, field), text in active:
                setattr(elements[i], field, text)
            return ET.tostring(root, encoding="utf-8", xml_declaration=True)
        raise ValueError("Unsupported export")


class BrigandAdapter(GenericAdapter):
    name = "brigand"

    def extract(self, project):
        from app.vendor.brigand import brigand_jp as legacy
        rows = []
        for path in source_files(project):
            if path.suffix.lower() != ".bsl":
                raise ValueError("Brigand adapter accepts individual BSL pilot files only")
            if path.stat().st_size>input_policy.MAX_TEXT_BYTES:raise ValueError('Input size limit exceeded')
            for original in legacy.parse_bsl(path, path.name):
                rows.append({"id": digest([str(path), original["id"]])[:24], "source": original["en"],
                             "path": str(path), "file_sha256": file_digest(path), "legacy": original,
                             "location": [original["byte_start"]],
                             "context_before": original.get("context_before", []),
                             "context_after": original.get("context_after", [])})
        if len(rows) > 200:
            raise ValueError("Brigand pilot limit is 200. Full production translation is locked.")
        return rows

    def render(self, path, rows, translations):
        from app.vendor.brigand import brigand_jp as legacy
        from app.vendor.brigand import layout
        records = []
        for row in rows:
            original = copy.deepcopy(row["legacy"])
            if row["id"] in translations:
                original.update(ja=translations[row["id"]], status="approved")
            records.append(original)
        patched = legacy.rebuild(path.read_bytes(), records, translated=True)
        # As in the original pilot builder: validate exact storage tokens first,
        # then materialize display wrapping without changing memory/source records.
        lines = patched.splitlines(keepends=True)
        for row in rows:
            if row["id"] not in translations:
                continue
            original = row["legacy"]
            if original["kind"] not in {"dialogue", "desc"}:
                continue
            parts = layout.pages(translations[row["id"]])
            if len(parts) > 1:
                raise ValueError("Brigand multipage text requires manual choice/binding review")
            index = original["line"] - 1
            line = lines[index]
            ending = b"\r\n" if line.endswith(b"\r\n") else b"\n" if line.endswith(b"\n") else b""
            delimiter = b"," if original["kind"] == "dialogue" else b"="
            prefix = line.rstrip(b"\r\n").split(delimiter, 1)[0]
            lines[index] = prefix + delimiter + parts[0].encode("cp932") + ending
        return b"".join(lines)


ADAPTERS = {"generic": GenericAdapter, "brigand": BrigandAdapter}

def register_adapter(name,factory):
    if name in ADAPTERS:raise ValueError('Adapter already registered')
    ADAPTERS[name]=factory


def adapter_for(project):
    return ADAPTERS[project.data["adapter"]]()


def export_files(project, records):
    """Revalidate and check every source hash before preparing any export."""
    from app.validators.engine import validate, blocking
    fresh = adapter_for(project).extract(project)
    known = {r["id"]: r for r in records}
    groups = {}
    translations = {}
    for row in fresh:
        path = Path(row["path"])
        groups.setdefault(path, []).append(row)
        saved = known.get(row["id"])
        if saved is None or saved["source"] != row["source"] or saved["file_sha256"] != row["file_sha256"]:
            raise ValueError("Source changed or not prepared. Prepare/run the project again.")
        allowed = {"APPROVED"} if project.data["adapter"] == "brigand" else {"PASSED", "APPROVED"}
        if saved["state"] in allowed and not blocking(validate(row, saved["translation"], project.data)):
            translations[row["id"]] = saved["translation"]
    if not translations:
        raise ValueError("No validated translations available to export")
    output = project.resolve(project.data["output_folder"])
    sources = source_files(project)
    prepared = []
    for path, rows in groups.items():
        name = path.name
        if sum(p.name.lower() == name.lower() for p in groups) > 1:
            name = f"{path.stem}-{digest(str(path.parent))[:8]}{path.suffix}"
        target = (output / name).resolve()
        if target in sources or target == project.path or target.is_relative_to(project.state) or not target.is_relative_to(output):
            raise ValueError("Export would overwrite a protected input/state/project")
        from app.core.destinations import guard_artifact
        guard_artifact(project,target)
        prepared.append((target, adapter_for(project).render(path, rows, translations)))
    output.mkdir(parents=True, exist_ok=True)
    for target, raw in prepared:
        write_bytes(target,raw)
    return {"files": [str(t) for t, _ in prepared], "translated": len(translations),
            "total": len(fresh), "unresolved_preserved_as_source": len(fresh) - len(translations)}
