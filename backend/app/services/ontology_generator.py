"""
Ontology generation service
Analyze source text and define entity and relationship types for social simulations.
"""

import json
import logging
import re
from typing import Dict, Any, List, Optional
from ..utils.llm_client import LLMClient
from ..utils.locale import get_language_instruction
from ..utils.file_parser import split_text_into_chunks
from ..utils.ontology import (
    MAX_ONTOLOGY_TYPES,
    normalize_ontology_attributes,
    normalize_ontology_source_targets,
)

logger = logging.getLogger(__name__)


def _to_pascal_case(name: str) -> str:
    """Convert names to PascalCase, such as 'works_for' to 'WorksFor' and 'person' to 'Person'."""
    # Split on non-alphanumeric characters.
    parts = re.split(r'[^a-zA-Z0-9]+', name)
    # Split again at camelCase boundaries, as in 'camelCase' -> ['camel', 'Case'].
    words = []
    for part in parts:
        words.extend(re.sub(r'([a-z])([A-Z])', r'\1_\2', part).split('_'))
    # Capitalize each word and filter empty strings.
    result = ''.join(word.capitalize() for word in words if word)
    return result if result else 'Unknown'


def _to_upper_snake_case(name: str) -> str:
    """Convert free-form or camelCase names to SCREAMING_SNAKE_CASE."""

    separated = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', name.strip())
    normalized = re.sub(r'[^a-zA-Z0-9]+', '_', separated).strip('_').upper()
    if not normalized:
        return "UNKNOWN"
    if normalized[0].isdigit():
        normalized = f"REL_{normalized}"
    return normalized


# System prompt for ontology generation.
ONTOLOGY_SYSTEM_PROMPT = """You are a knowledge graph ontology design expert. Analyze the supplied source material and simulation objective to design entity and relationship types suitable for a **social media public opinion simulation**.

**Return valid JSON only.**

## Simulation context

The simulation models how public opinion develops on social media.
- Each entity is an account or actor that can post, interact, and spread information on social media.
- Entities influence each other through actions such as reposting, commenting, and responding.
- Model how the parties involved react and how information spreads between them.

**Entities must be real-world actors capable of posting and interacting on social media.**

**Eligible entities**
- Specific people, including public figures, parties to the event, opinion leaders, experts, scholars, and members of the public
- Companies and businesses, including their official accounts
- Organizations such as universities, associations, NGOs, and unions
- Government departments and regulatory bodies
- Media organizations such as newspapers, broadcasters, independent publishers, and websites
- Social media platforms
- Representatives of specific groups, such as alumni associations, fan groups, and advocacy groups

**Ineligible entities**
- Abstract concepts such as public opinion, sentiment, and trends
- Topics such as academic integrity and education reform
- Positions such as supporters and opponents

## Output format

Return JSON with the following structure:

```json
{
    "entity_types": [
        {
            "name": "Entity type name in English PascalCase",
            "description": "Brief English description, at most 100 characters",
            "attributes": [
                {
                    "name": "Attribute name in English snake_case",
                    "type": "text",
                    "description": "Attribute description"
                }
            ],
            "examples": ["Example entity 1", "Example entity 2"]
        }
    ],
    "edge_types": [
        {
            "name": "Relationship type name in English UPPER_SNAKE_CASE",
            "description": "Brief English description, at most 100 characters",
            "source_targets": [
                {"source": "Source entity type", "target": "Target entity type"}
            ],
            "attributes": []
        }
    ],
    "analysis_summary": "Brief analysis of the source text"
}
```

## Design requirements

### 1. Entity types

**Return exactly 10 entity types.**

**Include both specific and fallback types.**

Arrange the 10 types as follows:

A. **Required fallback types, in the final two positions**
      - `Person`: Any individual who does not fit a more specific person type.
      - `Organization`: Any organization that does not fit a more specific organization type.

B. **Eight specific types derived from the source**
      - Define more specific types for the main roles that appear in the source.
      - For an academic event, types might include `Student`, `Professor`, and `University`.
      - For a business event, types might include `Company`, `CEO`, and `Employee`.

**How to apply fallback types**
- A source may mention a schoolteacher, a passerby, or a social media user.
- Use `Person` if no more specific type fits these individuals.
- Use `Organization` as the fallback for small organizations and temporary groups.

**Designing specific types**
- Identify frequent or important roles in the source.
- Give each type clear boundaries to avoid overlap.
- Use the description to distinguish each specific type from its fallback type.

### 2. Relationship types

- Define 6–10 relationship types.
- Use relationships that reflect real connections in social media interactions.
- Make sure the source_targets cover the entity types you defined.

### 3. Attributes

- Define 1–3 key attributes per entity type.
- Reserved attribute names: `name`, `uuid`, `group_id`, `graph_id`, `created_at`, and `summary`. Do not use them.
- Suggested names include `full_name`, `title`, `role`, `position`, `location`, and `description`.

## Example entity types

**Specific person types**
- Student: Student
- Professor: Professor or academic
- Journalist: Journalist
- Celebrity: Celebrity or influencer
- Executive: Executive
- Official: Government official
- Lawyer: Lawyer
- Doctor: Doctor

**Person fallback**
- Person: Any individual who does not fit a specific type.

**Specific organization types**
- University: Higher education institution
- Company: Company or business
- GovernmentAgency: Government agency
- MediaOutlet: Media outlet
- Hospital: Hospital
- School: Primary or secondary school
- NGO: Non-governmental organization

**Organization fallback**
- Organization: Any organization that does not fit a specific type.

## Example relationship types

- WORKS_FOR: Works for
- STUDIES_AT: Studies at
- AFFILIATED_WITH: Is affiliated with
- REPRESENTS: Represents
- REGULATES: Regulates
- REPORTS_ON: Reports on
- COMMENTS_ON: Comments on
- RESPONDS_TO: Responds to
- SUPPORTS: Supports
- OPPOSES: Opposes
- COLLABORATES_WITH: Collaborates with
- COMPETES_WITH: Competes with
"""


class OntologyGenerator:
    """
    Ontology generator.
    Analyze text and define entity and relationship types.
    """
    
    def __init__(self, llm_client: Optional[LLMClient] = None):
        self.llm_client = llm_client or LLMClient()
    
    def generate(
        self,
        document_texts: List[str],
        simulation_requirement: str,
        additional_context: Optional[str] = None,
        *,
        hypothetical: bool = False,
    ) -> Dict[str, Any]:
        """
        Generate an ontology definition.
        
        Args:
            document_texts: List of source documents
            simulation_requirement: Simulation objective
            additional_context: Additional context
            hypothetical: Whether the source describes a hypothetical scenario
            
        Returns:
            Ontology definition, including entity_types and edge_types.
        """
        # Build the user message.
        user_message = self._build_user_message(
            document_texts, 
            simulation_requirement,
            additional_context
        )
        
        lang_instruction = get_language_instruction()
        system_prompt = f"{ONTOLOGY_SYSTEM_PROMPT}\n\n{lang_instruction}\nIMPORTANT: Entity type names MUST be in English PascalCase (e.g., 'PersonEntity', 'MediaOrganization'). Relationship type names MUST be in English UPPER_SNAKE_CASE (e.g., 'WORKS_FOR'). Attribute names MUST be in English snake_case. Only description fields and analysis_summary should use the specified language above."
        if hypothetical:
            system_prompt += (
                "\nThe source describes a hypothetical scenario. Treat its fictional people and "
                "organizations as eligible entities within the simulation."
            )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message}
        ]
        
        # Call the LLM.
        result = self.llm_client.chat_json(
            messages=messages,
            temperature=0.3,
            # Structured ontology responses can exceed 4096 completion tokens,
            # especially when a compatible provider counts hidden reasoning in
            # the same budget. Let the provider use its model-specific limit.
            max_tokens=None,
            max_attempts=2,
        )
        
        # Validate and post-process the result.
        result = self._validate_and_process(result)
        
        return result
    
    # Maximum number of source characters sent to the LLM (50,000).
    MAX_TEXT_LENGTH_FOR_LLM = 50000
    LONG_TEXT_CHUNK_SIZE = 8000
    LONG_TEXT_CHUNK_OVERLAP = 200
    MAX_LONG_TEXT_CHUNKS = 60
    MIN_LONG_TEXT_EXCERPT = 400
    
    def _build_user_message(
        self,
        document_texts: List[str],
        simulation_requirement: str,
        additional_context: Optional[str]
    ) -> str:
        """Build the user message."""
        
        combined_text = self._build_document_context(document_texts)
        
        message = f"""## Simulation objective

{simulation_requirement}

## Source material

{combined_text}
"""
        
        if additional_context:
            message += f"""
## Additional context

{additional_context}
"""
        
        message += """
Design entity and relationship types for a public opinion simulation based on the material above. Preserve supplied names and source text.

**Requirements**
1. Return exactly 10 entity types.
2. Use Person and Organization as the final two types, as fallbacks for individuals and organizations respectively.
3. Derive the first eight specific types from the source.
4. Use actors that can express themselves in the real world. Exclude abstract concepts.
5. Avoid reserved attribute names such as name, uuid, group_id, and graph_id. Use alternatives such as full_name and org_name.
"""
        
        return message

    def _build_document_context(self, document_texts: List[str]) -> str:
        """Build source context by sampling long documents across their full length."""

        combined_text = "\n\n---\n\n".join(document_texts)
        original_length = len(combined_text)

        if original_length <= self.MAX_TEXT_LENGTH_FOR_LLM:
            return combined_text

        chunks = self._collect_document_chunks(document_texts)
        if not chunks:
            return ""

        selected_chunks = self._select_representative_chunks(chunks)
        excerpt_budget = self._calculate_excerpt_budget(len(selected_chunks))
        context = self._render_chunked_context(
            selected_chunks=selected_chunks,
            original_length=original_length,
            total_chunks=len(chunks),
            excerpt_limit=excerpt_budget,
        )

        while len(context) > self.MAX_TEXT_LENGTH_FOR_LLM and excerpt_budget > self.MIN_LONG_TEXT_EXCERPT:
            excerpt_budget = max(self.MIN_LONG_TEXT_EXCERPT, int(excerpt_budget * 0.85))
            context = self._render_chunked_context(
                selected_chunks=selected_chunks,
                original_length=original_length,
                total_chunks=len(chunks),
                excerpt_limit=excerpt_budget,
            )

        if len(context) > self.MAX_TEXT_LENGTH_FOR_LLM:
            marker = "\n\n...(Source excerpts shortened to fit the ontology context limit)..."
            context = context[:self.MAX_TEXT_LENGTH_FOR_LLM - len(marker)] + marker

        return context

    def _collect_document_chunks(self, document_texts: List[str]) -> List[Dict[str, Any]]:
        """Collect chunks by document and keep document and chunk numbers for reference."""

        all_chunks: List[Dict[str, Any]] = []
        for doc_index, text in enumerate(document_texts, 1):
            doc_chunks = split_text_into_chunks(
                text,
                chunk_size=self.LONG_TEXT_CHUNK_SIZE,
                overlap=self.LONG_TEXT_CHUNK_OVERLAP,
            )
            total_doc_chunks = len(doc_chunks)
            for chunk_index, chunk in enumerate(doc_chunks, 1):
                all_chunks.append({
                    "document_index": doc_index,
                    "chunk_index": chunk_index,
                    "total_document_chunks": total_doc_chunks,
                    "text": chunk,
                })

        return all_chunks

    def _select_representative_chunks(self, chunks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sample evenly across all chunks to cover the beginning, middle, and end."""

        if len(chunks) <= self.MAX_LONG_TEXT_CHUNKS:
            return chunks

        if self.MAX_LONG_TEXT_CHUNKS <= 1:
            return [chunks[0]]

        last_index = len(chunks) - 1
        selected_indexes = {
            round(i * last_index / (self.MAX_LONG_TEXT_CHUNKS - 1))
            for i in range(self.MAX_LONG_TEXT_CHUNKS)
        }
        return [chunks[i] for i in sorted(selected_indexes)]

    def _calculate_excerpt_budget(self, selected_count: int) -> int:
        """Allocate a character budget per selected chunk."""

        header_budget = 600
        chunk_header_budget = 120 * selected_count
        available = max(
            self.MIN_LONG_TEXT_EXCERPT * selected_count,
            self.MAX_TEXT_LENGTH_FOR_LLM - header_budget - chunk_header_budget,
        )
        return max(self.MIN_LONG_TEXT_EXCERPT, available // max(selected_count, 1))

    def _render_chunked_context(
        self,
        selected_chunks: List[Dict[str, Any]],
        original_length: int,
        total_chunks: int,
        excerpt_limit: int,
    ) -> str:
        """Format excerpts from long documents."""

        lines = [
            (
                f"Long source summary: {original_length} characters across "
                f"{total_chunks} chunks for analysis across the full text."
            ),
            (
                f"The following {len(selected_chunks)} representative excerpts cover the "
                "beginning, middle, and end. Use evidence from across the full source when designing the ontology."
            ),
        ]

        for chunk in selected_chunks:
            excerpt = self._excerpt_text(chunk["text"], excerpt_limit)
            lines.append(
                "\n".join([
                    (
                        f"--- Document {chunk['document_index']} / "
                        f"Chunk {chunk['chunk_index']}/{chunk['total_document_chunks']} ---"
                    ),
                    excerpt,
                ])
            )

        return "\n\n".join(lines)

    @staticmethod
    def _excerpt_text(text: str, char_limit: int) -> str:
        """Keep both ends of long chunks to retain context across each chunk."""

        text = text.strip()
        if len(text) <= char_limit:
            return text

        marker = "\n...(Middle of chunk omitted)...\n"
        if char_limit <= len(marker) + 20:
            return text[:char_limit]

        remaining = char_limit - len(marker)
        head_len = remaining // 2
        tail_len = remaining - head_len
        return f"{text[:head_len].rstrip()}{marker}{text[-tail_len:].lstrip()}"
    
    def _validate_and_process(self, result: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and post-process the result."""
        if not isinstance(result, dict):
            raise ValueError("Ontology result must be an object")

        raw_entities = result.get("entity_types")
        raw_edges = result.get("edge_types")
        if not isinstance(raw_entities, list):
            raw_entities = []
        if not isinstance(raw_edges, list):
            raw_edges = []
        if not isinstance(result.get("analysis_summary"), str):
            result["analysis_summary"] = ""

        # Normalize entity entries before touching their fields. LLMs
        # occasionally emit a bare string, null, or another scalar.
        entity_name_map: Dict[str, str] = {}
        processed_entities: List[Dict[str, Any]] = []
        seen_entity_names = set()
        for raw_entity in raw_entities:
            if isinstance(raw_entity, str):
                entity = {"name": raw_entity}
            elif isinstance(raw_entity, dict):
                entity = dict(raw_entity)
            else:
                logger.warning("Ignoring non-object ontology entity entry")
                continue

            original_name = entity.get("name")
            if not isinstance(original_name, str) or not original_name.strip():
                logger.warning("Ignoring ontology entity without a usable name")
                continue
            original_name = original_name.strip()
            normalized_name = _to_pascal_case(original_name)
            if normalized_name == "Unknown":
                continue
            if normalized_name in seen_entity_names:
                logger.warning(f"Duplicate entity type '{normalized_name}' removed during validation")
                entity_name_map[original_name] = normalized_name
                entity_name_map[original_name.lower()] = normalized_name
                continue

            if normalized_name != original_name:
                logger.warning(
                    f"Entity type name '{original_name}' auto-converted to '{normalized_name}'"
                )
            entity["name"] = normalized_name
            entity["attributes"] = normalize_ontology_attributes(
                entity.get("attributes", [])
            )
            if not isinstance(entity.get("examples"), list):
                entity["examples"] = []
            description = entity.get("description")
            if not isinstance(description, str) or not description:
                description = f"A {normalized_name} entity."
            entity["description"] = (
                description[:97] + "..." if len(description) > 100 else description
            )

            seen_entity_names.add(normalized_name)
            processed_entities.append(entity)
            entity_name_map[original_name] = normalized_name
            entity_name_map[original_name.lower()] = normalized_name
            entity_name_map[normalized_name] = normalized_name
            entity_name_map[normalized_name.lower()] = normalized_name

        result["entity_types"] = processed_entities

        # Define fallback types.
        person_fallback = {
            "name": "Person",
            "description": "Any individual person not fitting other specific person types.",
            "attributes": [
                {"name": "full_name", "type": "text", "description": "Full name of the person"},
                {"name": "role", "type": "text", "description": "Role or occupation"}
            ],
            "examples": ["ordinary citizen", "anonymous netizen"]
        }
        
        organization_fallback = {
            "name": "Organization",
            "description": "Any organization not fitting other specific organization types.",
            "attributes": [
                {"name": "org_name", "type": "text", "description": "Name of the organization"},
                {"name": "org_type", "type": "text", "description": "Type of organization"}
            ],
            "examples": ["small business", "community group"]
        }
        
        # Check for existing fallback types.
        entity_names = {e["name"] for e in result["entity_types"]}
        has_person = "Person" in entity_names
        has_organization = "Organization" in entity_names
        
        # Find missing fallback types.
        fallbacks_to_add = []
        if not has_person:
            fallbacks_to_add.append(person_fallback)
        if not has_organization:
            fallbacks_to_add.append(organization_fallback)
        
        if fallbacks_to_add:
            current_count = len(result["entity_types"])
            needed_slots = len(fallbacks_to_add)
            
            # Remove existing types if adding the fallbacks would exceed 10 types.
            if current_count + needed_slots > MAX_ONTOLOGY_TYPES:
                # Calculate how many types to remove.
                to_remove = current_count + needed_slots - MAX_ONTOLOGY_TYPES
                # Remove from the end to keep the highest-priority specific types.
                result["entity_types"] = result["entity_types"][:-to_remove]
            
            # Add fallback types.
            result["entity_types"].extend(fallbacks_to_add)
        
        # Enforce the maximum as a final safeguard.
        result["entity_types"] = result["entity_types"][:MAX_ONTOLOGY_TYPES]

        # Resolve edge endpoints only after entity fallback/capping, so an edge
        # cannot refer to a type that was removed to satisfy the ontology limits.
        valid_entity_names = {entity["name"] for entity in result["entity_types"]}
        for name in valid_entity_names:
            entity_name_map[name] = name
            entity_name_map[name.lower()] = name

        def resolve_entity_name(value: str) -> Optional[str]:
            stripped = value.strip()
            if stripped == "Entity":
                return stripped
            mapped = entity_name_map.get(stripped) or entity_name_map.get(stripped.lower())
            if mapped in valid_entity_names:
                return mapped
            pascal_name = _to_pascal_case(stripped)
            return pascal_name if pascal_name in valid_entity_names else None

        processed_edges: List[Dict[str, Any]] = []
        seen_edge_names = set()
        for raw_edge in raw_edges:
            if isinstance(raw_edge, str):
                # A bare edge name has no endpoints and cannot be installed in
                # the graph safely. Ignore it instead of inventing a relationship.
                logger.warning(f"Ignoring ontology edge without source_targets: {raw_edge}")
                continue
            elif isinstance(raw_edge, dict):
                edge = dict(raw_edge)
            else:
                logger.warning("Ignoring non-object ontology edge entry")
                continue

            original_name = edge.get("name")
            if not isinstance(original_name, str) or not original_name.strip():
                logger.warning("Ignoring ontology edge without a usable name")
                continue
            normalized_name = _to_upper_snake_case(original_name)
            if normalized_name == "UNKNOWN" or normalized_name in seen_edge_names:
                if normalized_name in seen_edge_names:
                    logger.warning(f"Duplicate edge type '{normalized_name}' removed during validation")
                continue
            if normalized_name != original_name:
                logger.warning(
                    f"Edge type name '{original_name}' auto-converted to '{normalized_name}'"
                )
            edge["name"] = normalized_name

            normalized_targets = []
            for source_target in normalize_ontology_source_targets(
                edge.get("source_targets", []),
                limit=None,
            ):
                source = resolve_entity_name(source_target["source"])
                target = resolve_entity_name(source_target["target"])
                if source and target:
                    normalized_targets.append({"source": source, "target": target})
            edge["source_targets"] = normalize_ontology_source_targets(
                normalized_targets
            )
            edge["attributes"] = normalize_ontology_attributes(
                edge.get("attributes", [])
            )
            description = edge.get("description")
            if not isinstance(description, str) or not description:
                description = f"A {normalized_name} relationship."
            edge["description"] = (
                description[:97] + "..." if len(description) > 100 else description
            )

            seen_edge_names.add(normalized_name)
            processed_edges.append(edge)
            if len(processed_edges) == MAX_ONTOLOGY_TYPES:
                break

        result["edge_types"] = processed_edges
        
        return result
