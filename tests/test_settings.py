from pathlib import Path

import pytest
from backend.apps.assets.exceptions import AssetStorageNotConfiguredError
from backend.apps.assets.storage import R2ObjectStorage
from backend.config.settings import Settings


def test_cors_origins_are_loaded_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "CORS_ORIGINS",
        '["https://app.example.com","https://admin.example.com"]',
    )

    settings = Settings(_env_file=None)

    assert settings.cors_origins == (
        "https://app.example.com",
        "https://admin.example.com",
    )


def test_r2_upload_expiration_is_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("R2_UPLOAD_URL_EXPIRE_SECONDS", "600")

    settings = Settings(_env_file=None)

    assert settings.r2_upload_url_expire_seconds == 600


def test_celery_settings_are_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://queue.example.test:6379/2")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://results.example.test:6379/3")
    monkeypatch.setenv("CELERY_TIMEZONE", "Asia/Yerevan")
    monkeypatch.setenv("CELERY_RESULT_EXPIRES_SECONDS", "3600")
    monkeypatch.setenv("CELERY_WORKER_CONCURRENCY", "4")
    monkeypatch.setenv("STATISTICS_CACHE_URL", "redis://cache.example.test:6379/4")
    monkeypatch.setenv("FCM_REGISTRATION_STALE_DAYS", "45")

    settings = Settings(_env_file=None)

    assert settings.celery_broker_url == "redis://queue.example.test:6379/2"
    assert settings.celery_result_backend == "redis://results.example.test:6379/3"
    assert settings.celery_timezone == "Asia/Yerevan"
    assert settings.celery_result_expires_seconds == 3600
    assert settings.celery_worker_concurrency == 4
    assert settings.statistics_cache_url == "redis://cache.example.test:6379/4"
    assert settings.fcm_registration_stale_days == 45


def test_sendgrid_settings_are_loaded_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENDGRID_API_KEY", "sendgrid-api-key")

    settings = Settings(_env_file=None)

    assert settings.sendgrid_api_key == "sendgrid-api-key"


def test_catalog_currency_is_loaded_and_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALOG_CURRENCY", "AMD")

    settings = Settings(_env_file=None)

    assert settings.catalog_currency == "AMD"
    with pytest.raises(ValueError):
        Settings(_env_file=None, catalog_currency="usd")


def test_yandex_geocoder_settings_are_loaded_and_validated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("YANDEX_GEOCODER_API_KEY", "server-key")
    monkeypatch.setenv("YANDEX_GEOCODER_LANGUAGE", "ru_RU")
    monkeypatch.setenv("YANDEX_GEOCODER_TIMEOUT_SECONDS", "3.5")
    monkeypatch.setenv("YANDEX_GEOCODER_MAX_DISTANCE_METERS", "175")

    settings = Settings(_env_file=None)

    assert settings.yandex_geocoder_api_key == "server-key"
    assert settings.yandex_geocoder_language == "ru_RU"
    assert settings.yandex_geocoder_timeout_seconds == 3.5
    assert settings.yandex_geocoder_max_distance_meters == 175

    with pytest.raises(ValueError):
        Settings(_env_file=None, yandex_geocoder_language="hy_AM")


def test_logging_settings_are_loaded_from_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("LOG_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("LOG_COMPONENT", "celery-worker")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("LOG_RETENTION_DAYS", "14")
    monkeypatch.setenv("LOG_ROTATION_UTC", "false")

    settings = Settings(_env_file=None)

    assert settings.log_directory == tmp_path
    assert settings.log_component == "celery-worker"
    assert settings.log_level == "WARNING"
    assert settings.log_retention_days == 14
    assert settings.log_rotation_utc is False


def test_sentry_settings_are_optional_and_validate_sampling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.invalid/1")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.25")
    monkeypatch.setenv("SENTRY_RELEASE", "test-release")

    settings = Settings(_env_file=None)

    assert settings.sentry_dsn == "https://public@example.invalid/1"
    assert settings.sentry_traces_sample_rate == 0.25
    assert settings.sentry_release == "test-release"
    with pytest.raises(ValueError):
        Settings(_env_file=None, sentry_traces_sample_rate=1.1)


@pytest.mark.parametrize("component", ["../api", "api/log", "API", "api.log", ""])
def test_logging_component_rejects_unsafe_file_names(component: str) -> None:
    with pytest.raises(ValueError):
        Settings(_env_file=None, log_component=component)


def test_r2_storage_requires_complete_configuration() -> None:
    settings = Settings(
        _env_file=None,
        r2_endpoint_url="",
        r2_access_key_id="",
        r2_secret_access_key="",
        r2_bucket_name="",
        r2_public_base_url="",
    )

    with pytest.raises(AssetStorageNotConfiguredError):
        R2ObjectStorage.from_settings(settings)
