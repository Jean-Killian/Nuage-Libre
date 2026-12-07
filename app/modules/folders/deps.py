"""Dependency injection of the folders module (see app/modules/users/deps.py)."""

from app.modules.folders.repository import SqlFoldersUnitOfWork
from app.modules.folders.service import FolderService


def get_folder_service() -> FolderService:
    return FolderService(uow_factory=SqlFoldersUnitOfWork)
