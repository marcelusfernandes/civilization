"""
Project context management
Persist project state on the server so the frontend can pass project IDs between requests.
"""

import os
import json
import uuid
import shutil
import tempfile
import threading
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional
from enum import Enum
from dataclasses import dataclass, field, asdict
from ..config import Config


class ProjectStatus(str, Enum):
    """Project states."""
    CREATED = "created"              # Created and files uploaded
    ONTOLOGY_GENERATED = "ontology_generated"  # Ontology generated
    GRAPH_BUILDING = "graph_building"    # Graph build in progress
    GRAPH_COMPLETED = "graph_completed"  # Graph build complete
    FAILED = "failed"                # Failed


@dataclass
class Project:
    """Project data model."""
    project_id: str
    name: str
    status: ProjectStatus
    created_at: str
    updated_at: str
    
    # File information
    files: List[Dict[str, str]] = field(default_factory=list)  # [{filename, path, size}]
    total_text_length: int = 0
    
    # Ontology data, populated after generation
    ontology: Optional[Dict[str, Any]] = None
    analysis_summary: Optional[str] = None
    
    # Graph data, populated after the build
    graph_id: Optional[str] = None
    graph_build_task_id: Optional[str] = None
    zep_batch_id: Optional[str] = None
    zep_batch_operation_id: Optional[str] = None
    
    # Configuration
    simulation_requirement: Optional[str] = None
    chunk_size: int = 500
    chunk_overlap: int = 50
    
    # Error details
    error: Optional[str] = None
    graph_provider: Optional[str] = None
    recovered_from_project_id: Optional[str] = None
    source_type: str = "upload"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to a dictionary."""
        return {
            "project_id": self.project_id,
            "name": self.name,
            "status": self.status.value if isinstance(self.status, ProjectStatus) else self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "files": self.files,
            "total_text_length": self.total_text_length,
            "ontology": self.ontology,
            "analysis_summary": self.analysis_summary,
            "graph_id": self.graph_id,
            "graph_build_task_id": self.graph_build_task_id,
            "zep_batch_id": self.zep_batch_id,
            "zep_batch_operation_id": self.zep_batch_operation_id,
            "simulation_requirement": self.simulation_requirement,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "graph_provider": self.graph_provider,
            "recovered_from_project_id": self.recovered_from_project_id,
            "source_type": self.source_type,
            "error": self.error
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Project':
        """Create from a dictionary."""
        status = data.get('status', 'created')
        if isinstance(status, str):
            status = ProjectStatus(status)
        
        return cls(
            project_id=data['project_id'],
            name=data.get('name', 'Unnamed Project'),
            status=status,
            created_at=data.get('created_at', ''),
            updated_at=data.get('updated_at', ''),
            files=data.get('files', []),
            total_text_length=data.get('total_text_length', 0),
            ontology=data.get('ontology'),
            analysis_summary=data.get('analysis_summary'),
            graph_id=data.get('graph_id'),
            graph_build_task_id=data.get('graph_build_task_id'),
            zep_batch_id=data.get('zep_batch_id'),
            zep_batch_operation_id=data.get('zep_batch_operation_id'),
            simulation_requirement=data.get('simulation_requirement'),
            chunk_size=data.get('chunk_size', 500),
            chunk_overlap=data.get('chunk_overlap', 50),
            error=data.get('error'),
            graph_provider=data.get('graph_provider'),
            recovered_from_project_id=data.get('recovered_from_project_id'),
            source_type=data.get('source_type', 'upload'),
        )


class ProjectManager:
    """Persist and retrieve projects."""
    
    # Root directory for project storage
    PROJECTS_DIR = os.path.join(Config.UPLOAD_FOLDER, 'projects')
    _metadata_lock = threading.Lock()
    
    @classmethod
    def _ensure_projects_dir(cls):
        """Ensure the project directory exists."""
        os.makedirs(cls.PROJECTS_DIR, exist_ok=True)
    
    @classmethod
    def _get_project_dir(cls, project_id: str) -> str:
        """Get the project directory path."""
        return os.path.join(cls.PROJECTS_DIR, project_id)
    
    @classmethod
    def _get_project_meta_path(cls, project_id: str) -> str:
        """Get the path to the project metadata file."""
        return os.path.join(cls._get_project_dir(project_id), 'project.json')
    
    @classmethod
    def _get_project_files_dir(cls, project_id: str) -> str:
        """Get the project's file storage directory."""
        return os.path.join(cls._get_project_dir(project_id), 'files')
    
    @classmethod
    def _get_project_text_path(cls, project_id: str) -> str:
        """Get the path to the project's extracted text."""
        return os.path.join(cls._get_project_dir(project_id), 'extracted_text.txt')
    
    @classmethod
    def create_project(cls, name: str = "Unnamed Project") -> Project:
        """
        Create a project.
        
        Args:
            name: Project name.
            
        Returns:
            The newly created Project.
        """
        cls._ensure_projects_dir()
        
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        now = datetime.now().isoformat()
        
        project = Project(
            project_id=project_id,
            name=name,
            status=ProjectStatus.CREATED,
            created_at=now,
            updated_at=now
        )
        
        # Create the project directory structure.
        project_dir = cls._get_project_dir(project_id)
        files_dir = cls._get_project_files_dir(project_id)
        os.makedirs(project_dir, exist_ok=True)
        os.makedirs(files_dir, exist_ok=True)
        
        # Save project metadata.
        cls.save_project(project)
        
        return project
    
    @classmethod
    def save_project(cls, project: Project) -> None:
        """Save project metadata."""
        project.updated_at = datetime.now().isoformat()
        meta_path = cls._get_project_meta_path(project.project_id)
        
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w', encoding='utf-8', dir=os.path.dirname(meta_path), delete=False,
            ) as temp:
                temp_path = Path(temp.name)
                json.dump(project.to_dict(), temp, ensure_ascii=False, indent=2)
            with cls._metadata_lock:
                os.replace(temp_path, meta_path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    
    @classmethod
    def get_project(cls, project_id: str) -> Optional[Project]:
        """
        Get a project.
        
        Args:
            project_id: Project ID.
            
        Returns:
            The Project, or None if it does not exist.
        """
        meta_path = cls._get_project_meta_path(project_id)
        
        with cls._metadata_lock:
            try:
                with open(meta_path, 'r', encoding='utf-8') as f:
                    return Project.from_dict(json.load(f))
            except FileNotFoundError:
                return None
    
    @classmethod
    def list_projects(cls, limit: Optional[int] = 50) -> List[Project]:
        """
        List all projects.
        
        Args:
            limit: Maximum number of results.
            
        Returns:
            Projects ordered from newest to oldest.
        """
        cls._ensure_projects_dir()
        
        projects = []
        for project_id in os.listdir(cls.PROJECTS_DIR):
            project = cls.get_project(project_id)
            if project:
                projects.append(project)
        
        # Sort by creation time, newest first.
        projects.sort(key=lambda p: p.created_at, reverse=True)
        
        return projects if limit is None else projects[:limit]

    @classmethod
    def find_projects_by_graph_id(cls, graph_id: str) -> List[Project]:
        """Return every persisted project that references this graph."""

        return [
            project
            for project in cls.list_projects(limit=None)
            if project.graph_id == graph_id
        ]
    
    @classmethod
    def delete_project(cls, project_id: str) -> bool:
        """
        Delete a project and all its files.
        
        Args:
            project_id: Project ID.
            
        Returns:
            Whether deletion succeeded.
        """
        project_dir = cls._get_project_dir(project_id)
        
        if not os.path.exists(project_dir):
            return False
        
        shutil.rmtree(project_dir)
        return True
    
    @classmethod
    def save_file_to_project(cls, project_id: str, file_storage, original_filename: str) -> Dict[str, str]:
        """
        Save an uploaded file to the project directory.
        
        Args:
            project_id: Project ID.
            file_storage: Flask FileStorage object.
            original_filename: Original filename.
            
        Returns:
            File information dictionary with filename, path and size.
        """
        files_dir = cls._get_project_files_dir(project_id)
        os.makedirs(files_dir, exist_ok=True)
        
        # Generate a safe filename.
        ext = os.path.splitext(original_filename)[1].lower()
        safe_filename = f"{uuid.uuid4().hex[:8]}{ext}"
        file_path = os.path.join(files_dir, safe_filename)
        
        # Save the file.
        file_storage.save(file_path)
        
        # Get the file size.
        file_size = os.path.getsize(file_path)
        
        return {
            "original_filename": original_filename,
            "saved_filename": safe_filename,
            "path": file_path,
            "size": file_size
        }
    
    @classmethod
    def save_extracted_text(cls, project_id: str, text: str) -> None:
        """Save the extracted text."""
        text_path = cls._get_project_text_path(project_id)
        with open(text_path, 'w', encoding='utf-8') as f:
            f.write(text)
    
    @classmethod
    def get_extracted_text(cls, project_id: str) -> Optional[str]:
        """Get the extracted text."""
        text_path = cls._get_project_text_path(project_id)
        
        if not os.path.exists(text_path):
            return None
        
        with open(text_path, 'r', encoding='utf-8') as f:
            return f.read()
    
    @classmethod
    def get_project_files(cls, project_id: str) -> List[str]:
        """Get paths to all project files."""
        files_dir = cls._get_project_files_dir(project_id)
        
        if not os.path.exists(files_dir):
            return []
        
        return [
            os.path.join(files_dir, f) 
            for f in os.listdir(files_dir) 
            if os.path.isfile(os.path.join(files_dir, f))
        ]
