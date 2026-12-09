import pytest
from pydantic import ValidationError

from app.core.config import Settings


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgresql://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgres://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
        ("postgresql+asyncpg://u:p@h:5432/db", "postgresql+asyncpg://u:p@h:5432/db"),
    ],
)
def test_database_url_uses_asyncpg_driver(given: str, expected: str) -> None:
    assert Settings(_env_file=None, database_url=given).database_url == expected  # type: ignore[call-arg]


def test_missing_database_url_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_missing_jwt_secret_fails_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError, match="jwt_secret"):
        Settings(_env_file=None, database_url="postgresql://x")  # type: ignore[call-arg]


def test_short_jwt_secret_rejected() -> None:
    with pytest.raises(ValidationError, match="jwt_secret"):
        Settings(_env_file=None, database_url="postgresql://x", jwt_secret="short")  # type: ignore[call-arg]


def test_cors_origins_are_split_and_trimmed() -> None:
    s = Settings(
        database_url="postgresql://x", cors_origins=" https://a.app/ , http://localhost:3000,"
    )
    assert s.cors_origin_list == ["https://a.app", "http://localhost:3000"]


def test_invalid_storage_backend_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql://x", storage_backend="s3")  # type: ignore[arg-type]


def test_settings_read_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://env:pw@db:5432/x")
    monkeypatch.setenv("STORAGE_BACKEND", "railway")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.database_url.startswith("postgresql+asyncpg://env:pw@db")
    assert s.storage_backend == "railway"


def test_gdrive_needs_all_four_variables() -> None:
    from app.core.config import Settings
    from app.services.storage.factory import build_storage

    base = {"database_url": "postgresql://x/y", "jwt_secret": "s" * 32, "_env_file": None}
    partial = Settings(**base, gdrive_client_id="id", gdrive_client_secret="secret")  # type: ignore[arg-type]
    assert not partial.gdrive_configured
    assert sorted(build_storage(partial).backends) == ["railway"]
    full = Settings(
        **base,  # type: ignore[arg-type]
        gdrive_client_id="id",
        gdrive_client_secret="secret",
        gdrive_refresh_token="refresh",
        gdrive_folder_id="folder",
    )
    assert sorted(build_storage(full).backends) == ["gdrive", "railway"]
