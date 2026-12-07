"""Dependency injection of the users module.

FastAPI calls these functions (through ``Depends()``) to build what a route
needs. This is where the module chooses its concrete adapters: the service
receives the SQL unit of work here, and nowhere else. A test can replace
any of these functions with ``app.dependency_overrides``.
"""

from app.modules.users.repository import SqlUsersUnitOfWork
from app.modules.users.service import UserService


def get_user_service() -> UserService:
    return UserService(uow_factory=SqlUsersUnitOfWork)
