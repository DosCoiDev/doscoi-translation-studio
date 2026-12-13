from pathlib import Path
def guard_artifact(project,path):
    from app.adapters.files import source_files
    target=Path(path).resolve()
    sources=set(source_files(project)) if project.data['inputs'] or project.data['input_folder'] else set()
    protected=sources|{project.path}|{project.resolve(d['path']) for d in project.data['rag']['documents']}
    if target in protected or target.is_relative_to(project.state):raise ValueError('Artifact cannot overwrite source, reference, project or state')
    from app.core.input_policy import project_document
    if project_document(target) is not None:raise ValueError('Artifact cannot overwrite another project settings file')
    if any((parent/'studio.sqlite3').is_file() for parent in target.parents):raise ValueError('Artifact cannot be written inside another state directory')
    return target
