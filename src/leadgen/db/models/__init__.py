"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from leadgen.db.models.auth_event import EVENT_TYPES, AuthEvent
from leadgen.db.models.auth_session import AuthSession
from leadgen.db.models.company import Company
from leadgen.db.models.contact import Contact
from leadgen.db.models.run import Run
from leadgen.db.models.run_result import RunResult
from leadgen.db.models.user import ROLE_ADMIN, ROLE_USER, ROLES, User

__all__ = [
    "AuthEvent",
    "AuthSession",
    "Company",
    "Contact",
    "EVENT_TYPES",
    "ROLE_ADMIN",
    "ROLE_USER",
    "ROLES",
    "Run",
    "RunResult",
    "User",
]
