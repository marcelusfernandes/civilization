from collections.abc import Mapping
from dataclasses import dataclass, field
import math
import os
from pathlib import Path
from urllib.parse import urlsplit


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class DatabaseSettings:
    uri: str
    user: str
    password: str = field(repr=False)
    database: str = "neo4j"


@dataclass(frozen=True)
class ModelSettings:
    url: str
    model: str
    key: str = field(repr=False)


@dataclass(frozen=True)
class Settings:
    database: DatabaseSettings
    generation: ModelSettings
    embedding: ModelSettings
    embedding_dimensions: int
    token: str = field(repr=False)
    startup_timeout: float = 90
    operation_timeout: float = 60
    health_timeout: float = 3
    shutdown_timeout: float = 10

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        if env is None:
            env = os.environ
        errors: list[str] = []

        def required(name: str) -> str:
            value = env.get(name, "").strip()
            if not value:
                errors.append(f"{name} is required")
            return value

        def uri(name: str, schemes: set[str]) -> str:
            value = required(name)
            try:
                parsed = urlsplit(value)
                valid = (
                    parsed.scheme in schemes and parsed.hostname and parsed.port != 0
                    and parsed.username is None and parsed.password is None
                    and not parsed.fragment and not parsed.query
                    and not any(ch.isspace() for ch in value)
                )
            except ValueError:
                valid = False
            if value and not valid:
                errors.append(f"{name} must be a service URL without credentials")
            return value

        def secret(name: str, *, minimum: int = 1) -> str:
            value = env.get(name, "").strip()
            filename = env.get(f"{name}_FILE", "").strip()
            if value and filename:
                errors.append(f"Set only one of {name} and {name}_FILE")
            elif filename:
                try:
                    value = Path(filename).read_text(encoding="utf-8").strip()
                except (OSError, UnicodeError):
                    errors.append(f"{name}_FILE cannot be read")
                    return ""
            if len(value) < minimum or any(not 33 <= ord(ch) <= 126 for ch in value):
                errors.append(f"{name} must contain at least {minimum} printable non-space ASCII characters")
            return value

        def model(prefix: str) -> ModelSettings:
            return ModelSettings(
                uri(f"{prefix}_BASE_URL", {"http", "https"}),
                required(f"{prefix}_MODEL"),
                secret(f"{prefix}_API_KEY"),
            )

        def timeout(name: str, default: int) -> float:
            try:
                value = float(env.get(name, default))
                if math.isfinite(value) and 0 < value <= 600:
                    return value
            except ValueError:
                pass
            errors.append(f"{name} must be a positive number up to 600 seconds")
            return default

        database = DatabaseSettings(
            uri("GRAPH_NEO4J_URI", {"bolt", "bolt+s", "bolt+ssc", "neo4j", "neo4j+s", "neo4j+ssc"}),
            env.get("GRAPH_NEO4J_USER", "neo4j").strip() or "neo4j",
            secret("GRAPH_NEO4J_PASSWORD"),
            env.get("GRAPH_NEO4J_DATABASE", "neo4j").strip() or "neo4j",
        )
        generation = model("GRAPH_GENERATION")
        embedding = model("GRAPH_EMBEDDING")
        try:
            dimensions = int(required("GRAPH_EMBEDDING_DIMENSIONS"))
            if not 1 <= dimensions <= 4096:
                raise ValueError
        except ValueError:
            dimensions = 0
            if env.get("GRAPH_EMBEDDING_DIMENSIONS"):
                errors.append("GRAPH_EMBEDDING_DIMENSIONS must be an integer from 1 to 4096")
        settings = cls(
            database, generation, embedding, dimensions, secret("GRAPH_SERVICE_TOKEN", minimum=32),
            timeout("GRAPH_STARTUP_TIMEOUT", 90), timeout("GRAPH_OPERATION_TIMEOUT", 60),
            timeout("GRAPH_HEALTH_TIMEOUT", 3), timeout("GRAPH_SHUTDOWN_TIMEOUT", 10),
        )
        if errors:
            raise ConfigurationError("; ".join(errors))
        return settings
