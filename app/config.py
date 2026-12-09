"""Configuration shared by the API, seed and Foundry deployment commands."""
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'


@dataclass(frozen=True)
class Settings:
    foundry_project_endpoint: str | None
    model_deployment: str | None
    database_url: str


def load_settings() -> Settings:
    load_dotenv(ROOT / '.env', override=False)
    return Settings(
        foundry_project_endpoint=os.getenv('FOUNDRY_PROJECT_ENDPOINT'),
        model_deployment=os.getenv('MODEL_DEPLOYMENT'),
        database_url=os.getenv('DATABASE_URL', 'postgresql+psycopg://shop:shop@localhost:5434/shop'),
    )
