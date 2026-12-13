from __future__ import annotations

import argparse
import json
import signal
from pathlib import Path

from app import __version__
from app.core.config import Project, write_json
from app.core.pipeline import Control, prepare, run, export
from app.storage.database import Store
from app.rag.knowledge import KnowledgeBase
from app.backends.http import TranslationBackend,translation_backend
from app.reviewers.service import export_request, import_result, edit_translation
from app.validators.engine import validate
from app.vendor.brigand.local_runtime import StateLock
from app.benchmark.lab import compare, export_report, run_models, snapshot
from app.core.revalidation import revalidate,import_results
from app.core.exports import import_review


def main(argv=None):
    parser = argparse.ArgumentParser(description="DosCoi Translation Studio · local-first QA workbench")
    parser.add_argument("--version", action="version", version=f"DosCoi Translation Studio {__version__} - Developer Preview")
    parser.add_argument("--project", "-p", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("gui")
    for name in ("prepare", "status", "models", "index"):
        commands.add_parser(name)
    new=commands.add_parser('new');new.add_argument('path',type=Path)
    duplicate=commands.add_parser('duplicate');duplicate.add_argument('path',type=Path)
    saveas=commands.add_parser('save-as');saveas.add_argument('path',type=Path)
    ex=commands.add_parser('export');ex.add_argument('--mode',choices=['validated','draft','review'],default='validated');ex.add_argument('--confirm-draft',action='store_true')
    val=commands.add_parser('validate');val.add_argument('--scope',choices=['all','selected','violations'],default='all');val.add_argument('--ids',nargs='*')
    old=commands.add_parser('import-results');old.add_argument('path',type=Path)
    rd=commands.add_parser('review-data-import');rd.add_argument('path',type=Path)
    start = commands.add_parser("run")
    start.add_argument("--retry-failed", action="store_true")
    scenarios=commands.add_parser('scenarios');scenarios.add_argument('--out',type=Path,required=True);scenarios.add_argument('--labels',nargs='+',choices=list('ABCDE'))
    pipelines=commands.add_parser('pipelines');pipelines.add_argument('--out',type=Path,required=True);pipelines.add_argument('--engines',type=Path,required=True);pipelines.add_argument('--repeats',type=int,default=3);pipelines.add_argument('--labels',nargs='+',choices=['F1','F2','F3','F4','F5','F6'])
    commands.add_parser('capabilities');commands.add_parser('plamo-detect');commands.add_parser('plamo-check');commands.add_parser('codex-inspect')
    request = commands.add_parser("review-export")
    request.add_argument("path", type=Path)
    result = commands.add_parser("review-import")
    result.add_argument("path", type=Path)
    edit = commands.add_parser("edit")
    edit.add_argument("id")
    edit.add_argument("--text-file", type=Path, required=True)
    edit.add_argument("--approve", action="store_true")
    snap = commands.add_parser("snapshot")
    snap.add_argument("path", type=Path)
    snap.add_argument("--label", required=True)
    bench = commands.add_parser("benchmark")
    bench.add_argument("--models", nargs="+", required=True)
    bench.add_argument("--out", type=Path, required=True)
    bench.add_argument("--blind", action="store_true")
    comp = commands.add_parser("compare")
    comp.add_argument("files", type=Path, nargs="+")
    comp.add_argument("--out", type=Path, required=True)
    comp.add_argument("--blind", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "gui":
        from app.gui.main import main as gui_main
        return gui_main([str(args.project)] if args.project else [])
    if args.command=='new':
        if args.path.exists():parser.error('New project path already exists')
        Project.new(args.path).save();return 0
    if not args.project:
        parser.error("--project is required")
    project = Project.load(args.project)
    output = None
    try:
        if args.command == "prepare":
            output = prepare(project)
        elif args.command=='save-as':output={'project':str(project.save_as(args.path).path)}
        elif args.command=='duplicate':output={'project':str(project.duplicate(args.path).path)}
        elif args.command=='validate':output=revalidate(project,args.scope,args.ids)
        elif args.command=='import-results':output=import_results(project,args.path)
        elif args.command=='review-data-import':output=import_review(project,json.loads(args.path.read_text(encoding='utf-8-sig')))
        elif args.command=='scenarios':
            from app.benchmark.scenarios import run_scenarios
            control=Control();signal.signal(signal.SIGINT,lambda *_:control.stop.set())
            output=run_scenarios(project,args.out,args.labels,control,lambda e:print(json.dumps(e,ensure_ascii=False),flush=True))
        elif args.command=='pipelines':
            from app.benchmark.pipelines import run_pipelines
            control=Control();signal.signal(signal.SIGINT,lambda *_:control.stop.set())
            output=run_pipelines(project,json.loads(args.engines.read_text(encoding='utf-8-sig')),args.out,args.repeats,args.labels,control,lambda e:print(json.dumps(e,ensure_ascii=False),flush=True))
        elif args.command=='capabilities':
            from app.backends.capabilities import profile
            output=profile(project.data['engine'])
        elif args.command=='plamo-detect':
            from app.backends.plamo import detect
            output=detect()
        elif args.command=='plamo-check':
            if project.data['engine']['backend']!='PLaMo Dedicated Backend':raise ValueError('Select PLaMo Dedicated Backend first')
            output=translation_backend(project.data['engine']).verify()
        elif args.command=='codex-inspect':
            from app.reviewers.codex_bridge import inspect
            output=inspect()
        elif args.command == "run":
            control = Control()
            signal.signal(signal.SIGINT, lambda *_: control.stop.set())
            output = run(project, control, lambda event: print(json.dumps(event, ensure_ascii=False), flush=True), args.retry_failed)
        elif args.command == "models":
            output = translation_backend(project.data["engine"], project.data["permissions"]).models()
        elif args.command == "index":
            output = KnowledgeBase(project).rebuild()
        elif args.command == "export":
            output = export(project,args.mode,args.confirm_draft)
        elif args.command == "snapshot":
            output = snapshot(project, args.label)
            write_json(args.path, output)
        elif args.command == "benchmark":
            output = export_report(compare(project, run_models(project, args.models), args.blind), args.out)
        elif args.command == "compare":
            output = export_report(compare(project, [json.loads(p.read_text(encoding="utf-8-sig")) for p in args.files], args.blind), args.out)
        else:
            with StateLock(project.state):
                store = Store(project.state)
                try:
                    if args.command == "status":
                        output = store.metrics()
                    elif args.command == "validate":
                        output = {r["id"]: edit_translation(project, store, r["id"], r["translation"], "revalidate")
                                  for r in store.rows() if r["translation"]}
                    elif args.command == "review-export":
                        output = export_request(project, store, args.path)
                    elif args.command == "review-import":
                        output = import_result(project, store, json.loads(args.path.read_text(encoding="utf-8-sig")))
                    elif args.command == "edit":
                        output = edit_translation(project, store, args.id, args.text_file.read_text(encoding="utf-8"), "approve" if args.approve else "manual_edit")
                finally:
                    store.close()
    except (ValueError, RuntimeError, PermissionError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
