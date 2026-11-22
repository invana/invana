"""Settings refuse unsafe production values."""

import pytest
from pydantic import ValidationError

from invana.backend.core.config import DEV_DATABASE_URL, Settings


def test_production_refuses_the_development_database_password() -> None:
    with pytest.raises(ValidationError, match="development password"):
        Settings(env="production", database_url=DEV_DATABASE_URL, _env_file=None)
