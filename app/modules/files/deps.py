"""Dependency injection of the files module (see app/modules/users/deps.py).

The file service gets four collaborators: the disk adapter, the settings,
the SQL unit of work, and the folders module's service (which fits the
``FolderLookup`` port).
"""

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.modules.files.repository import SqlFilesUnitOfWork
from app.modules.files.service import FileService
from app.modules.files.storage import FileStorage
from app.modules.folders import FolderService, get_folder_service


def get_file_storage(settings: Settings = Depends(get_settings)) -> FileStorage:
    return FileStorage(settings.storage_dir)


def get_file_service(
    storage: FileStorage = Depends(get_file_storage),
    settings: Settings = Depends(get_settings),
    folders: FolderService = Depends(get_folder_service),
) -> FileService:
    return FileService(storage=storage, settings=settings, uow_factory=SqlFilesUnitOfWork, folders=folders)
