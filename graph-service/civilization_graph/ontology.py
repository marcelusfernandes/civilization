"""Translate normalized Civilization ontology definitions into extraction models."""

from collections import defaultdict
from dataclasses import dataclass
import re

from pydantic import BaseModel, Field, create_model

from .protocol import OperationError

_ATTRIBUTE_TYPES = {"text": str, "string": str, "integer": int, "number": float, "boolean": bool}
_RESERVED_FIELDS = {
    "uuid", "name", "group_id", "graph_id", "name_embedding", "summary", "created_at",
    "fact", "fact_embedding", "valid_at", "invalid_at", "expired_at", "episodes", "labels",
    "source_node_uuid", "target_node_uuid",
}
_RESERVED_ENTITIES = {"Entity", "Episodic", "Node", "Community", "Saga", "CivilizationGraph"}


@dataclass
class ExtractionTypes:
    entities: dict[str, type[BaseModel]]
    edges: dict[str, type[BaseModel]]
    pairs: dict[tuple[str, str], list[str]]


def _unsupported() -> OperationError:
    return OperationError(422, "unsupported_ontology")


def _list(value: object) -> list:
    if not isinstance(value, list):
        raise _unsupported()
    return value


def _model(spec: dict, name: str) -> type[BaseModel]:
    fields = {}
    for attribute in _list(spec.get("attributes", [])):
        if not isinstance(attribute, dict):
            raise _unsupported()
        key = attribute.get("name")
        kind = attribute.get("type", "text")
        if (
            not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key)
            or key in _RESERVED_FIELDS or key.startswith("model_") or key in fields
            or hasattr(BaseModel, key) or not isinstance(kind, str) or kind not in _ATTRIBUTE_TYPES
        ):
            raise _unsupported()
        description = attribute.get("description", key)
        if not isinstance(description, str):
            raise _unsupported()
        fields[key] = (_ATTRIBUTE_TYPES[kind] | None, Field(default=None, description=description))

    description = spec.get("description", name)
    if not isinstance(description, str):
        raise _unsupported()
    return create_model(name, __doc__=description, **fields)


def extraction_types(ontology: object) -> ExtractionTypes:
    if not isinstance(ontology, dict):
        raise _unsupported()

    entities = {}
    edges = {}
    pairs = defaultdict(list)
    for spec in _list(ontology.get("entity_types")):
        name = spec.get("name") if isinstance(spec, dict) else None
        if (
            not isinstance(name, str) or not re.fullmatch(r"[A-Z][A-Za-z0-9]{0,63}", name)
            or name in entities or name in _RESERVED_ENTITIES
        ):
            raise _unsupported()
        entities[name] = _model(spec, name)

    for spec in _list(ontology.get("edge_types")):
        name = spec.get("name") if isinstance(spec, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", name) or name in edges:
            raise _unsupported()
        edges[name] = _model(spec, name)
        targets = _list(spec.get("source_targets"))
        if not targets:
            raise _unsupported()
        for pair in targets:
            if not isinstance(pair, dict):
                raise _unsupported()
            source, target = pair.get("source"), pair.get("target")
            if not all(isinstance(endpoint, str) and endpoint in entities for endpoint in (source, target)):
                raise _unsupported()
            if name not in pairs[source, target]:
                pairs[source, target].append(name)

    return ExtractionTypes(entities, edges, dict(pairs))
