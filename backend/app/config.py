from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CHEMERP_", extra="ignore")

    env: str = "dev"
    database_url: str = "postgresql+psycopg://chemerp:chemerp@localhost:5432/chemerp"
    # Dev-only default. Production startup refuses to run with this value.
    jwt_secret: str = "dev-only-insecure-secret-change-me"
    jwt_expire_minutes: int = 720
    business_tz: str = "Asia/Shanghai"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    # Local attachment store (contract scans, SDS/COA PDFs, proof of delivery). Not in git; back it up with the DB.
    attachment_dir: str = "var/attachments"
    attachment_max_mb: int = 20


settings = Settings()

if settings.env == "prod" and settings.jwt_secret.startswith("dev-only"):
    raise RuntimeError("CHEMERP_JWT_SECRET must be set in production")
