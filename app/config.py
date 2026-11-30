import os


class Settings:
    """Settings come from environment variables (ConfigMap / Secret in Kubernetes)."""

    def __init__(self) -> None:
        self.database_url: str = os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://sacco:sacco@localhost:5432/sacco",
        )
        self.app_name: str = os.getenv("APP_NAME", "sacco-transactions-api")
        self.log_level: str = os.getenv("LOG_LEVEL", "INFO")


settings = Settings()
