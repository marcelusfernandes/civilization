"""Read legacy project artifacts and stage an isolated Graphiti recovery copy."""

import json
import tempfile
from datetime import datetime
from pathlib import Path
from shutil import copy2
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from ...models.project import Project, ProjectManager, ProjectStatus
from ...utils.file_parser import FileParser
from ..ontology_generator import OntologyGenerator
from ..text_processor import TextProcessor
from .lifecycle import is_local_graph


def is_legacy_project(project: Project) -> bool:
    if project.graph_provider == "graphiti" or is_local_graph(project.graph_id):
        return False
    return bool(
        project.graph_provider == "zep" or project.graph_id
        or project.zep_batch_id or project.zep_batch_operation_id
    )


def _local_file(path: Path) -> bool:
    return not path.is_symlink() and path.is_file()


def _stored_uploads(directory: Path) -> list[Path]:
    uploads = directory / "files"
    if uploads.resolve() != directory.resolve() / "files" or not uploads.is_dir():
        return []
    return sorted(path for path in uploads.iterdir() if _local_file(path))


def _source_text(directory: Path) -> str:
    path = directory / "extracted_text.txt"
    if not _local_file(path):
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""


def recovery_source(project: Project) -> str | None:
    directory = Path(ProjectManager._get_project_dir(project.project_id))
    if _source_text(directory).strip():
        return "extracted_text"
    if any(FileParser.is_supported(path) for path in _stored_uploads(directory)):
        return "uploads"
    return None


class RecoveryUnavailable(ValueError):
    pass


def create_recovery_copy(original: Project) -> Project:
    """Publish the copy only after its independent inputs and backup are complete."""
    directory = Path(ProjectManager._get_project_dir(original.project_id))
    project_id = f"proj_{uuid4().hex}"
    target = Path(ProjectManager._get_project_dir(project_id))
    now = datetime.now().isoformat()

    with tempfile.TemporaryDirectory(prefix=".legacy-recovery-", dir=target.parent) as scratch:
        staging = Path(scratch) / project_id
        files = staging / "files"
        files.mkdir(parents=True)
        with ZipFile(staging / "legacy-backup.zip", "x", ZIP_DEFLATED) as backup:
            for name in ("project.json", "extracted_text.txt"):
                path = directory / name
                if _local_file(path):
                    backup.write(path, name)
            for path in _stored_uploads(directory):
                copy2(path, files / path.name)
                backup.write(files / path.name, f"files/{path.name}")

        source_text = _source_text(directory)
        if not source_text.strip():
            documents = []
            for path in sorted(files.iterdir()):
                if FileParser.is_supported(path):
                    text = TextProcessor.preprocess_text(FileParser.extract_text(str(path)))
                    if text.strip():
                        documents.append(f"=== {path.name} ===\n{text}")
            source_text = "\n\n".join(documents)
        if not source_text.strip():
            raise RecoveryUnavailable("No usable source text was found.")

        ontology = original.ontology
        analysis_summary = original.analysis_summary
        if not ontology:
            requirement = original.simulation_requirement
            if not requirement or not requirement.strip():
                raise RecoveryUnavailable("The saved ontology and simulation requirement are missing.")
            generated = OntologyGenerator().generate(
                document_texts=[source_text], simulation_requirement=requirement,
            )
            ontology = {
                "entity_types": generated.get("entity_types", []),
                "edge_types": generated.get("edge_types", []),
            }
            analysis_summary = generated.get("analysis_summary")

        chunk_size = original.chunk_size
        chunk_overlap = original.chunk_overlap
        if (
            type(chunk_size) is not int or chunk_size <= 0
            or type(chunk_overlap) is not int or not 0 <= chunk_overlap < chunk_size
        ):
            chunk_size, chunk_overlap = 500, 50

        project = Project(
            project_id=project_id,
            name=original.name,
            status=ProjectStatus.ONTOLOGY_GENERATED,
            created_at=now,
            updated_at=now,
            files=[{"filename": name, "size": (files / name).stat().st_size}
                   for name in sorted(path.name for path in files.iterdir())],
            total_text_length=len(source_text),
            ontology=ontology,
            analysis_summary=analysis_summary,
            simulation_requirement=original.simulation_requirement,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            graph_provider="graphiti",
            recovered_from_project_id=original.project_id,
        )
        (staging / "extracted_text.txt").write_text(source_text, encoding="utf-8")
        (staging / "project.json").write_text(
            json.dumps(project.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8",
        )
        staging.rename(target)
    return project
