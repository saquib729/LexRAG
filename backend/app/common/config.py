from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Application
    APP_NAME: str = "LexRag"
    ENVIRONMENT: str = "development"
    # Preserve library defaults unless the serving image sets a smaller budget.
    EMBEDDING_THREADS: int | None = Field(default=None, ge=1)
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=15)

    APP_ORIGIN: str = ""
    RELEASE_MODE: Literal["demo", "full"] = "demo"
    ALLOWED_USER_IDS: str = ""
    REQUESTS_PER_MINUTE: int = Field(default=60, ge=1, le=600)
    AI_PER_USER_MINUTE: int = Field(default=6, ge=1, le=60)
    AI_GLOBAL_MINUTE: int = Field(default=12, ge=1, le=600)
    AI_DAILY_LIMIT: int = Field(default=100, ge=0, le=100000)
    AI_CONCURRENT: int = Field(default=2, ge=1, le=8)
    AI_TIMEOUT_SECONDS: int = Field(default=120, ge=5, le=300)
    MAX_QUERY_CHARS: int = Field(default=2000, ge=64, le=8000)
    AI_MAX_OUTPUT_TOKENS: int = Field(default=2048, ge=128, le=8192)
    AI_GRAPH_STEPS: int = Field(default=16, ge=2, le=100)

    @property
    def production(self) -> bool:
        return self.ENVIRONMENT == "production"
    
    # API keys
    GEMINI_API_KEY: str
    # Optional: used only by legacy evaluation scripts that call Qwen/DeepSeek.
    DASHSCOPE_API_KEY: str = ""
    
    # Database
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    
    POSTGRES_DB_CORPUS: str
    POSTGRES_DB_USERS: str
    POSTGRES_DB_MAIN: str
    
    DATABASE_URL_CORPUS: str
    DATABASE_URL_USERS: str
    DATABASE_URL_MAIN: str
    
    # Qdrant
    QDRANT_CORPUS_COLLECTION_NAME: str = "legal_docs"
    # Older imports use an unnamed vector. The server indexer calls it "dense".
    QDRANT_CORPUS_DENSE_VECTOR: str = ""
    QDRANT_ACTS_COLLECTION_NAME: str = "legal_acts"
    DENSE_MODEL_NAME: str = "BAAI/bge-large-en-v1.5"
    SPARSE_MODEL_NAME: str = "Qdrant/bm25"
    QDRANT_INFERENCE_CUDA: bool = True
    QDRANT_URL: str
    # QDRANT__SERVICE__API_KEY: str
    
    
    # frontend
    # VITE_FRONTEND_API_URL: str
    
    # user and group identifier
    UID : int = 1000
    GID: int = 1000

    
    # debug settings
    @property
    def DEBUG(self) -> bool:
        return self.ENVIRONMENT == "development"
    
    # docker will inject env variables to container's enviornment and pydantic will read from the container's environment too
    
    model_config = SettingsConfigDict(
        env_file=Path(__file__).parents[3] / ".env",
        extra="ignore"
    )
    
    def get_setting_value(self, var_name: str):
        return getattr(self, var_name, None)


# Create a global settings instance
settings = Settings() #type: ignore
