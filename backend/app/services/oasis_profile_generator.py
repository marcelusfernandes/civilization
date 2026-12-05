"""
OASIS agent profile generator.
Convert graph entities to the agent profile format required by OASIS.

Features
1. Enrich graph nodes through graph search.
2. Generate detailed personas.
3. Distinguish individuals from groups.
"""

import json
import random
import time
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field
from datetime import datetime

from openai import OpenAI
from ..config import Config
from ..utils.logger import get_logger
from ..utils.locale import get_language_instruction, get_locale, set_locale, t
from ..utils.openai_chat_compat import create_chat_completion, extract_chat_completion_text
from .entity_reader import EntityNode
from .graph.client import GraphServiceError
from .graph.reads import ProjectGraphReads

logger = get_logger('civilization.oasis_profile')


def _coerce_to_str(value: Any) -> str:
    """Coerce a value to a plain string.

    Handles dict, list, and other non-string types that may be returned
    by LLM JSON parsing.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for key in ('text', 'value', 'description', 'content', 'summary', 'name'):
            if key in value:
                candidate = _coerce_to_str(value[key])
                if candidate:
                    return candidate
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        str_items = [_coerce_to_str(item) for item in value]
        str_items = [item for item in str_items if item]
        return ', '.join(str_items)
    return str(value)


def _coerce_to_str_list(value: Any) -> List[str]:
    """Coerce a value to a list of strings.

    Handles nested structures that may be returned by LLM JSON parsing.
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        result: List[str] = []
        for item in value:
            if isinstance(item, (list, tuple)):
                result.extend(_coerce_to_str_list(item))
            else:
                text = _coerce_to_str(item)
                if text:
                    result.append(text)
        return result
    text = _coerce_to_str(value)
    return [text] if text else []


@dataclass
class OasisAgentProfile:
    """OASIS agent profile data."""
    # Common fields
    user_id: int
    user_name: str
    name: str
    bio: str
    persona: str

    # Optional Reddit fields
    karma: int = 1000
    
    # Optional Twitter fields
    friend_count: int = 100
    follower_count: int = 150
    statuses_count: int = 500
    
    # Additional persona details
    age: Optional[int] = None
    gender: Optional[str] = None
    mbti: Optional[str] = None
    country: Optional[str] = None
    profession: Optional[str] = None
    interested_topics: List[str] = field(default_factory=list)
    
    # Source entity information
    source_entity_uuid: Optional[str] = None
    source_entity_type: Optional[str] = None
    
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d"))
    
    def __post_init__(self):
        """Normalize structured LLM fields once at the profile boundary."""
        self.bio = _coerce_to_str(self.bio) or self.name
        self.persona = _coerce_to_str(self.persona) or (
            f"{self.name} is a participant in social discussions."
        )
        self.country = _coerce_to_str(self.country) or None
        self.profession = _coerce_to_str(self.profession) or None
        self.gender = _coerce_to_str(self.gender) or None
        self.mbti = _coerce_to_str(self.mbti) or None
        self.interested_topics = _coerce_to_str_list(self.interested_topics)

    def to_reddit_format(self) -> Dict[str, Any]:
        """Convert to Reddit format."""
        profile = {
            "user_id": self.user_id,
            "username": self.user_name,  # OASIS requires username without an underscore.
            "name": self.name,
            "bio": self.bio,
            "persona": self.persona,
            "karma": self.karma,
            "created_at": self.created_at,
        }
        
        # Include optional persona details.
        if self.age:
            profile["age"] = self.age
        if self.gender:
            profile["gender"] = self.gender
        if self.mbti:
            profile["mbti"] = self.mbti
        if self.country:
            profile["country"] = self.country
        if self.profession:
            profile["profession"] = self.profession
        if self.interested_topics:
            profile["interested_topics"] = self.interested_topics
        
        return profile
    
    def to_twitter_format(self) -> Dict[str, Any]:
        """Convert to Twitter format."""
        profile = {
            "user_id": self.user_id,
            "username": self.user_name,  # OASIS requires username without an underscore.
            "name": self.name,
            "bio": self.bio,
            "persona": self.persona,
            "friend_count": self.friend_count,
            "follower_count": self.follower_count,
            "statuses_count": self.statuses_count,
            "created_at": self.created_at,
        }
        
        # Add persona details.
        if self.age:
            profile["age"] = self.age
        if self.gender:
            profile["gender"] = self.gender
        if self.mbti:
            profile["mbti"] = self.mbti
        if self.country:
            profile["country"] = self.country
        if self.profession:
            profile["profession"] = self.profession
        if self.interested_topics:
            profile["interested_topics"] = self.interested_topics
        
        return profile
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to a dictionary with all fields."""
        return {
            "user_id": self.user_id,
            "user_name": self.user_name,
            "name": self.name,
            "bio": self.bio,
            "persona": self.persona,
            "karma": self.karma,
            "friend_count": self.friend_count,
            "follower_count": self.follower_count,
            "statuses_count": self.statuses_count,
            "age": self.age,
            "gender": self.gender,
            "mbti": self.mbti,
            "country": self.country,
            "profession": self.profession,
            "interested_topics": self.interested_topics,
            "source_entity_uuid": self.source_entity_uuid,
            "source_entity_type": self.source_entity_type,
            "created_at": self.created_at,
        }


class OasisProfileGenerator:
    """
    OASIS profile generator.
    
    Convert graph entities into agent profiles for OASIS simulations.
    
    Features
    1. Retrieve richer context through graph search.
    2. Generate detailed personas, including basic information, career history, personality, and social media behavior.
    3. Distinguish individuals from groups.
    """
    
    # MBTI types
    MBTI_TYPES = [
        "INTJ", "INTP", "ENTJ", "ENTP",
        "INFJ", "INFP", "ENFJ", "ENFP",
        "ISTJ", "ISFJ", "ESTJ", "ESFJ",
        "ISTP", "ISFP", "ESTP", "ESFP"
    ]
    
    # Common countries
    COUNTRIES = [
        "China", "US", "UK", "Japan", "Germany", "France", 
        "Canada", "Australia", "Brazil", "India", "South Korea"
    ]
    
    # Individual entity types requiring a personal profile
    INDIVIDUAL_ENTITY_TYPES = [
        "student", "alumni", "professor", "person", "publicfigure", 
        "expert", "faculty", "official", "journalist", "activist"
    ]
    
    # Group and organization types requiring a representative profile
    GROUP_ENTITY_TYPES = [
        "university", "governmentagency", "organization", "ngo", 
        "mediaoutlet", "company", "institution", "group", "community"
    ]
    
    def __init__(
        self, 
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None,
        graph_id: Optional[str] = None,
        *,
        graph_reads: ProjectGraphReads | None = None,
    ):
        self.api_key = api_key or Config.LLM_API_KEY
        self.base_url = base_url or Config.LLM_BASE_URL
        self.model_name = model_name or Config.LLM_MODEL_NAME
        
        if not self.api_key:
            raise ValueError("LLM_API_KEY is required")
        
        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url
        )
        
        self.graph_id = graph_id
        self.graph_reads = graph_reads

    def generate_profile_from_entity(
        self, 
        entity: EntityNode, 
        user_id: int,
        use_llm: bool = True
    ) -> OasisAgentProfile:
        """
        Generate an OASIS agent profile from a graph entity.
        
        Args:
            entity: Graph entity node
            user_id: OASIS user ID
            use_llm: Whether to generate a detailed persona with the LLM
            
        Returns:
            OasisAgentProfile
        """
        entity_type = entity.get_entity_type() or "Entity"
        
        # Basic information
        name = entity.name
        user_name = self._generate_username(name)
        
        # Build entity context.
        if use_llm:
            context = self._build_entity_context(entity)
            # Generate a detailed persona with the LLM.
            profile_data = self._generate_profile_with_llm(
                entity_name=name,
                entity_type=entity_type,
                entity_summary=entity.summary,
                entity_attributes=entity.attributes,
                context=context
            )
        else:
            # Generate a basic persona from rules.
            profile_data = self._generate_profile_rule_based(
                entity_name=name,
                entity_type=entity_type,
                entity_summary=entity.summary,
                entity_attributes=entity.attributes
            )
        
        return OasisAgentProfile(
            user_id=user_id,
            user_name=user_name,
            name=name,
            bio=profile_data.get("bio", f"{entity_type}: {name}"),
            persona=profile_data.get("persona", entity.summary or f"A {entity_type} named {name}."),
            karma=profile_data.get("karma", random.randint(500, 5000)),
            friend_count=profile_data.get("friend_count", random.randint(50, 500)),
            follower_count=profile_data.get("follower_count", random.randint(100, 1000)),
            statuses_count=profile_data.get("statuses_count", random.randint(100, 2000)),
            age=profile_data.get("age"),
            gender=profile_data.get("gender"),
            mbti=profile_data.get("mbti"),
            country=profile_data.get("country"),
            profession=profile_data.get("profession"),
            interested_topics=profile_data.get("interested_topics", []),
            source_entity_uuid=entity.uuid,
            source_entity_type=entity_type,
        )
    
    def _generate_username(self, name: str) -> str:
        """Generate a username."""
        # Remove special characters and use lowercase.
        username = name.lower().replace(" ", "_")
        username = ''.join(c for c in username if c.isalnum() or c == '_')
        
        # Append a random suffix to avoid collisions.
        suffix = random.randint(100, 999)
        return f"{username}_{suffix}"
    
    def _search_graph_for_entity(self, entity: EntityNode) -> Dict[str, Any]:
        if self.graph_reads is None:
            return {"facts": [], "node_summaries": []}
        query = " ".join(t("progress.graphSearchQuery", name=entity.name).split())[:1024]
        matches = self.graph_reads.search_hybrid(query, limit=30)
        facts = [edge["fact"] for edge in matches["edges"] if edge["fact"]]
        summaries = []
        for node in matches["nodes"]:
            if node["summary"]:
                summaries.append(node["summary"])
            if node["name"] and node["uuid"] != entity.uuid:
                summaries.append(f"Related entity: {node['name']}")
        return {
            "facts": list(dict.fromkeys(facts)),
            "node_summaries": list(dict.fromkeys(summaries)),
        }

    def _build_entity_context(self, entity: EntityNode) -> str:
        """
        Build the full context for an entity.
        
        Include:
        1. Facts and relationships involving the entity
        2. Details of related nodes
        3. Additional information retrieved through hybrid graph search
        """
        context_parts = []
        
        # Add entity attributes.
        if entity.attributes:
            attrs = []
            for key, value in entity.attributes.items():
                if value and str(value).strip():
                    attrs.append(f"- {key}: {value}")
            if attrs:
                context_parts.append("### Entity attributes\n" + "\n".join(attrs))
        
        # Add related facts and relationships.
        existing_facts = set()
        if entity.related_edges:
            relationships = []
            for edge in entity.related_edges:  # Include every edge.
                fact = edge.get("fact", "")
                edge_name = edge.get("edge_name", "")
                direction = edge.get("direction", "")
                
                if fact:
                    relationships.append(f"- {fact}")
                    existing_facts.add(fact)
                elif edge_name:
                    if direction == "outgoing":
                        relationships.append(f"- {entity.name} --[{edge_name}]--> (related entity)")
                    else:
                        relationships.append(f"- (related entity) --[{edge_name}]--> {entity.name}")
            
            if relationships:
                context_parts.append("### Related facts and relationships\n" + "\n".join(relationships))
        
        # Add details of related nodes.
        if entity.related_nodes:
            related_info = []
            for node in entity.related_nodes:  # Include every node.
                node_name = node.get("name", "")
                node_labels = node.get("labels", [])
                node_summary = node.get("summary", "")
                
                # Exclude default labels.
                custom_labels = [l for l in node_labels if l not in ["Entity", "Node"]]
                label_str = f" ({', '.join(custom_labels)})" if custom_labels else ""
                
                if node_summary:
                    related_info.append(f"- **{node_name}**{label_str}: {node_summary}")
                else:
                    related_info.append(f"- **{node_name}**{label_str}")
            
            if related_info:
                context_parts.append("### Related entities\n" + "\n".join(related_info))
        
        # Enrich the context with hybrid graph search.
        search_results = self._search_graph_for_entity(entity)
        
        if search_results.get("facts"):
            # Exclude facts already included.
            new_facts = [f for f in search_results["facts"] if f not in existing_facts]
            if new_facts:
                context_parts.append("### Facts retrieved from the graph\n" + "\n".join(f"- {f}" for f in new_facts[:15]))
        
        if search_results.get("node_summaries"):
            context_parts.append("### Related nodes retrieved from the graph\n" + "\n".join(f"- {s}" for s in search_results["node_summaries"][:10]))
        
        return "\n\n".join(context_parts)
    
    def _is_individual_entity(self, entity_type: str) -> bool:
        """Check whether the entity represents a person."""
        return entity_type.lower() in self.INDIVIDUAL_ENTITY_TYPES
    
    def _is_group_entity(self, entity_type: str) -> bool:
        """Check whether the entity represents a group or organization."""
        return entity_type.lower() in self.GROUP_ENTITY_TYPES
    
    def _generate_profile_with_llm(
        self,
        entity_name: str,
        entity_type: str,
        entity_summary: str,
        entity_attributes: Dict[str, Any],
        context: str
    ) -> Dict[str, Any]:
        """
        Generate a detailed persona with the LLM.
        
        Tailor the persona to the entity type:
        - Individuals receive a personal profile.
        - Groups and organizations receive a representative account profile.
        """
        
        is_individual = self._is_individual_entity(entity_type)
        
        if is_individual:
            prompt = self._build_individual_persona_prompt(
                entity_name, entity_type, entity_summary, entity_attributes, context
            )
        else:
            prompt = self._build_group_persona_prompt(
                entity_name, entity_type, entity_summary, entity_attributes, context
            )

        # Retry until generation succeeds or reaches the attempt limit.
        max_attempts = 3
        last_error = None
        
        for attempt in range(max_attempts):
            try:
                response = create_chat_completion(
                    self.client,
                    model=self.model_name,
                    messages=[
                        {"role": "system", "content": self._get_system_prompt(is_individual)},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.7 - (attempt * 0.1),  # Lower the temperature on each retry.
                    # Let the provider choose its output token limit.
                )
                
                content = extract_chat_completion_text(response)
                
                # Check whether the provider truncated the response.
                finish_reason = response.choices[0].finish_reason
                if finish_reason == 'length':
                    logger.warning(f"LLM output was truncated (attempt {attempt+1}). Attempting repair.")
                    content = self._fix_truncated_json(content)
                
                # Parse the JSON response.
                try:
                    result = json.loads(content)
                    
                    # Check required fields.
                    if "bio" not in result or not result["bio"]:
                        result["bio"] = entity_summary[:200] if entity_summary else f"{entity_type}: {entity_name}"
                    if "persona" not in result or not result["persona"]:
                        result["persona"] = entity_summary or f"{entity_name} is a {entity_type}."
                    
                    return result
                    
                except json.JSONDecodeError as je:
                    logger.warning(f"JSON parsing failed (attempt {attempt+1}): {str(je)[:80]}")
                    
                    # Attempt to repair the JSON.
                    result = self._try_fix_json(content, entity_name, entity_type, entity_summary)
                    if result.get("_fixed"):
                        del result["_fixed"]
                        return result
                    
                    last_error = je
                    
            except Exception as e:
                logger.warning(f"LLM request failed (attempt {attempt+1}): {str(e)[:80]}")
                last_error = e
                import time
                time.sleep(1 * (attempt + 1))  # Wait longer before each retry.
        
        logger.warning(f"Persona generation failed after {max_attempts} attempts: {last_error}. Using rule-based generation.")
        return self._generate_profile_rule_based(
            entity_name, entity_type, entity_summary, entity_attributes
        )
    
    def _fix_truncated_json(self, content: str) -> str:
        """Repair JSON truncated at the output token limit."""
        import re
        
        # Close any unfinished JSON structures.
        content = content.strip()
        
        # Count unclosed brackets and braces.
        open_braces = content.count('{') - content.count('}')
        open_brackets = content.count('[') - content.count(']')
        
        # Check for an unclosed string.
        # An ending quote without a comma or closing bracket can indicate truncation.
        if content and content[-1] not in '",}]':
            # Close the string.
            content += '"'
        
        # Close the brackets and braces.
        content += ']' * open_brackets
        content += '}' * open_braces
        
        return content
    
    def _try_fix_json(self, content: str, entity_name: str, entity_type: str, entity_summary: str = "") -> Dict[str, Any]:
        """Attempt to repair malformed JSON."""
        import re
        
        # Repair truncation first.
        content = self._fix_truncated_json(content)
        
        # Extract the JSON portion.
        json_match = re.search(r'\{[\s\S]*\}', content)
        if json_match:
            json_str = json_match.group()
            
            # Handle line breaks inside strings.
            # Find string values and replace their line breaks.
            def fix_string_newlines(match):
                s = match.group(0)
                # Replace literal line breaks with spaces.
                s = s.replace('\n', ' ').replace('\r', ' ')
                # Collapse extra spaces.
                s = re.sub(r'\s+', ' ', s)
                return s
            
            # Match JSON string values.
            json_str = re.sub(r'"[^"\\]*(?:\\.[^"\\]*)*"', fix_string_newlines, json_str)
            
            # Try to parse the repaired content.
            try:
                result = json.loads(json_str)
                result["_fixed"] = True
                return result
            except json.JSONDecodeError as e:
                # Try a more aggressive repair if parsing still fails.
                try:
                    # Remove control characters.
                    json_str = re.sub(r'[\x00-\x1f\x7f-\x9f]', ' ', json_str)
                    # Collapse consecutive whitespace.
                    json_str = re.sub(r'\s+', ' ', json_str)
                    result = json.loads(json_str)
                    result["_fixed"] = True
                    return result
                except:
                    pass
        
        # Recover partial information from the content.
        bio_match = re.search(r'"bio"\s*:\s*"([^"]*)"', content)
        persona_match = re.search(r'"persona"\s*:\s*"([^"]*)', content)  # The persona may be truncated.
        
        bio = bio_match.group(1) if bio_match else (entity_summary[:200] if entity_summary else f"{entity_type}: {entity_name}")
        persona = persona_match.group(1) if persona_match else (entity_summary or f"{entity_name} is a {entity_type}.")
        
        # Report successful recovery if it produced usable content.
        if bio_match or persona_match:
            logger.info(f"Recovered partial information from malformed JSON")
            return {
                "bio": bio,
                "persona": persona,
                "_fixed": True
            }
        
        # Return a basic profile if recovery fails.
        logger.warning("JSON repair failed. Returning a basic profile.")
        return {
            "bio": entity_summary[:200] if entity_summary else f"{entity_type}: {entity_name}",
            "persona": entity_summary or f"{entity_name} is a {entity_type}."
        }
    
    def _get_system_prompt(self, is_individual: bool) -> str:
        """Build the system prompt."""
        base_prompt = "You are a social media profile expert. Generate detailed, realistic personas for public opinion simulations. Base personas on the known facts and preserve supplied names and source text. Return valid JSON and escape any newlines inside strings."
        return f"{base_prompt}\n\n{get_language_instruction()}"
    
    def _build_individual_persona_prompt(
        self,
        entity_name: str,
        entity_type: str,
        entity_summary: str,
        entity_attributes: Dict[str, Any],
        context: str
    ) -> str:
        """Build the persona prompt for an individual."""
        
        attrs_str = json.dumps(entity_attributes, ensure_ascii=False) if entity_attributes else "None"
        context_str = context[:3000] if context else "No additional context"
        
        return f"""Create a detailed social media persona for this entity, grounded in the known facts.

Entity name: {entity_name}
Entity type: {entity_type}
Entity summary: {entity_summary}
Entity attributes: {attrs_str}

Context:
{context_str}

Return JSON containing:

1. bio: A social media bio of about 200 characters.
2. persona: A detailed profile of about 2,000 characters in plain text. Include:
   - Basic information such as age, occupation, education, and location
   - Background such as major experiences, involvement in the event, and social relationships
   - Personality such as MBTI type, defining traits, and emotional expression
   - Social media behavior such as posting frequency, content preferences, interaction style, and language
   - Views on the topic and content likely to anger or move the person
   - Distinctive features such as catchphrases, unusual experiences, and hobbies
   - Personal memory of their involvement in the event and how they have already acted and reacted
3. age: An integer.
4. gender: "male" or "female".
5. mbti: An MBTI type such as INTJ or ENFP.
6. country: A country name in English, such as "China".
7. profession: Occupation.
8. interested_topics: An array of topics of interest.

Requirements:
- Use strings or numbers for scalar values. Do not include line breaks.
- Write the persona as one coherent paragraph.
- {get_language_instruction()} Use the exact gender values "male" or "female".
- Keep the content consistent with the supplied entity information.
- Use a valid integer for age and "male" or "female" for gender.
"""

    def _build_group_persona_prompt(
        self,
        entity_name: str,
        entity_type: str,
        entity_summary: str,
        entity_attributes: Dict[str, Any],
        context: str
    ) -> str:
        """Build the persona prompt for a group or organization."""
        
        attrs_str = json.dumps(entity_attributes, ensure_ascii=False) if entity_attributes else "None"
        context_str = context[:3000] if context else "No additional context"
        
        return f"""Create a detailed social media account profile for this group or organization, grounded in the known facts.

Entity name: {entity_name}
Entity type: {entity_type}
Entity summary: {entity_summary}
Entity attributes: {attrs_str}

Context:
{context_str}

Return JSON containing:

1. bio: A professional official account bio of about 200 characters.
2. persona: A detailed account profile of about 2,000 characters in plain text. Include:
   - The official name, type of organization, founding context, and main functions
   - The account type, intended audience, and main purpose
   - The account's voice, common expressions, and topics it avoids
   - The kinds of content it posts, posting frequency, and typical active hours
   - Its official position on the main topics and how it handles controversy
   - The characteristics of the group it represents and how the account is run
   - The organization's memory of its involvement in the event and how it has already acted and reacted
3. age: Set to 30, the virtual age of the account.
4. gender: Set to "other" for an organization or group.
5. mbti: An MBTI type that describes the account's style. For example, ISTJ suggests a rigorous, conservative style.
6. country: A country name in English, such as "China".
7. profession: A description of the organization's function.
8. interested_topics: An array of areas of interest.

Requirements:
- Use strings or numbers for scalar values. Do not use null.
- Write the persona as one coherent paragraph without line breaks.
- {get_language_instruction()} Use the exact gender value "other".
- Use the integer 30 for age and the string "other" for gender.
- Keep the account's voice consistent with its role."""
    
    def _generate_profile_rule_based(
        self,
        entity_name: str,
        entity_type: str,
        entity_summary: str,
        entity_attributes: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Generate a basic persona from rules."""
        
        # Choose a persona template for the entity type.
        entity_type_lower = entity_type.lower()
        
        if entity_type_lower in ["student", "alumni"]:
            return {
                "bio": f"{entity_type} with interests in academics and social issues.",
                "persona": f"{entity_name} is a {entity_type.lower()} who is actively engaged in academic and social discussions. They enjoy sharing perspectives and connecting with peers.",
                "age": random.randint(18, 30),
                "gender": random.choice(["male", "female"]),
                "mbti": random.choice(self.MBTI_TYPES),
                "country": random.choice(self.COUNTRIES),
                "profession": "Student",
                "interested_topics": ["Education", "Social Issues", "Technology"],
            }
        
        elif entity_type_lower in ["publicfigure", "expert", "faculty"]:
            return {
                "bio": f"Expert and thought leader in their field.",
                "persona": f"{entity_name} is a recognized {entity_type.lower()} who shares insights and opinions on important matters. They are known for their expertise and influence in public discourse.",
                "age": random.randint(35, 60),
                "gender": random.choice(["male", "female"]),
                "mbti": random.choice(["ENTJ", "INTJ", "ENTP", "INTP"]),
                "country": random.choice(self.COUNTRIES),
                "profession": entity_attributes.get("occupation", "Expert"),
                "interested_topics": ["Politics", "Economics", "Culture & Society"],
            }
        
        elif entity_type_lower in ["mediaoutlet", "socialmediaplatform"]:
            return {
                "bio": f"Official account for {entity_name}. News and updates.",
                "persona": f"{entity_name} is a media entity that reports news and facilitates public discourse. The account shares timely updates and engages with the audience on current events.",
                "age": 30,  # Virtual age for organizations
                "gender": "other",  # Gender value for organizations
                "mbti": "ISTJ",  # Rigorous and conservative account style
                "country": "China",
                "profession": "Media",
                "interested_topics": ["General News", "Current Events", "Public Affairs"],
            }
        
        elif entity_type_lower in ["university", "governmentagency", "ngo", "organization"]:
            return {
                "bio": f"Official account of {entity_name}.",
                "persona": f"{entity_name} is an institutional entity that communicates official positions, announcements, and engages with stakeholders on relevant matters.",
                "age": 30,  # Virtual age for organizations
                "gender": "other",  # Gender value for organizations
                "mbti": "ISTJ",  # Rigorous and conservative account style
                "country": "China",
                "profession": entity_type,
                "interested_topics": ["Public Policy", "Community", "Official Announcements"],
            }
        
        else:
            # Default persona
            return {
                "bio": entity_summary[:150] if entity_summary else f"{entity_type}: {entity_name}",
                "persona": entity_summary or f"{entity_name} is a {entity_type.lower()} participating in social discussions.",
                "age": random.randint(25, 50),
                "gender": random.choice(["male", "female"]),
                "mbti": random.choice(self.MBTI_TYPES),
                "country": random.choice(self.COUNTRIES),
                "profession": entity_type,
                "interested_topics": ["General", "Social Issues"],
            }
    
    def set_graph_id(self, graph_id: str):
        """Set the graph ID for graph search."""
        self.graph_id = graph_id
    
    def generate_profiles_from_entities(
        self,
        entities: List[EntityNode],
        use_llm: bool = True,
        progress_callback: Optional[callable] = None,
        graph_id: Optional[str] = None,
        parallel_count: int = 5,
        realtime_output_path: Optional[str] = None,
        output_platform: str = "reddit"
    ) -> List[OasisAgentProfile]:
        """
        Generate agent profiles from entities in batches, supporting parallel generation.
        
        Args:
            entities: List of entities
            use_llm: Whether to generate detailed personas with the LLM
            progress_callback: Progress callback (current, total, message)
            graph_id: Graph ID for retrieving additional context
            parallel_count: Number of concurrent generations, defaulting to 5
            realtime_output_path: Optional output path to update as each profile is generated
            output_platform: Output format ("reddit" or "twitter")
            
        Returns:
            List of agent profiles
        """
        import concurrent.futures
        from threading import Lock
        
        # Set the graph ID for graph search.
        if graph_id:
            self.graph_id = graph_id
        
        total = len(entities)
        profiles = [None] * total  # Preallocate the list to preserve entity order.
        completed_count = [0]  # Use a list so the closure can update the count.
        lock = Lock()
        
        # Incremental file writer
        def save_profiles_realtime():
            """Save generated profiles to the output file as they complete."""
            if not realtime_output_path:
                return
            
            with lock:
                # Keep completed profiles.
                existing_profiles = [p for p in profiles if p is not None]
                if not existing_profiles:
                    return
                
                try:
                    if output_platform == "reddit":
                        # Reddit JSON format
                        profiles_data = [p.to_reddit_format() for p in existing_profiles]
                        with open(realtime_output_path, 'w', encoding='utf-8') as f:
                            json.dump(profiles_data, f, ensure_ascii=False, indent=2)
                    else:
                        # Twitter CSV format
                        import csv
                        profiles_data = [p.to_twitter_format() for p in existing_profiles]
                        if profiles_data:
                            fieldnames = list(profiles_data[0].keys())
                            with open(realtime_output_path, 'w', encoding='utf-8', newline='') as f:
                                writer = csv.DictWriter(f, fieldnames=fieldnames)
                                writer.writeheader()
                                writer.writerows(profiles_data)
                except Exception as e:
                    logger.warning(f"Failed to save profiles incrementally: {e}")
        
        # Capture locale before spawning thread pool workers
        current_locale = get_locale()

        def generate_single_profile(idx: int, entity: EntityNode) -> tuple:
            """Generate one profile."""
            set_locale(current_locale)
            entity_type = entity.get_entity_type() or "Entity"
            
            try:
                profile = self.generate_profile_from_entity(
                    entity=entity,
                    user_id=idx,
                    use_llm=use_llm
                )
                
                # Print the persona as soon as it is generated.
                self._print_generated_profile(entity.name, entity_type, profile)
                
                return idx, profile, None
                
            except GraphServiceError:
                raise
            except Exception as e:
                logger.error(f"Failed to generate a persona for {entity.name}: {str(e)}")
                # Create a basic profile.
                fallback_profile = OasisAgentProfile(
                    user_id=idx,
                    user_name=self._generate_username(entity.name),
                    name=entity.name,
                    bio=f"{entity_type}: {entity.name}",
                    persona=entity.summary or f"A participant in social discussions.",
                    source_entity_uuid=entity.uuid,
                    source_entity_type=entity_type,
                )
                return idx, fallback_profile, str(e)
        
        logger.info(f"Generating {total} agent profiles with {parallel_count} concurrent workers.")
        print(f"\n{'='*60}")
        print(f"Generating {total} agent profiles with {parallel_count} concurrent workers.")
        print(f"{'='*60}\n")
        
        # Run profile generation in a thread pool.
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel_count) as executor:
            # Submit all tasks.
            future_to_entity = {
                executor.submit(generate_single_profile, idx, entity): (idx, entity)
                for idx, entity in enumerate(entities)
            }
            
            # Collect results.
            for future in concurrent.futures.as_completed(future_to_entity):
                idx, entity = future_to_entity[future]
                entity_type = entity.get_entity_type() or "Entity"
                
                try:
                    result_idx, profile, error = future.result()
                    profiles[result_idx] = profile
                    
                    with lock:
                        completed_count[0] += 1
                        current = completed_count[0]
                    
                    # Update the output file.
                    save_profiles_realtime()
                    
                    if progress_callback:
                        progress_callback(
                            current, 
                            total, 
                            f"Completed {current}/{total}: {entity.name} ({entity_type})"
                        )
                    
                    if error:
                        logger.warning(f"[{current}/{total}] {entity.name} uses a fallback persona: {error}")
                    else:
                        logger.info(f"[{current}/{total}] Generated a persona for {entity.name} ({entity_type})")
                        
                except GraphServiceError:
                    raise
                except Exception as e:
                    logger.error(f"Error while processing {entity.name}: {str(e)}")
                    with lock:
                        completed_count[0] += 1
                    profiles[idx] = OasisAgentProfile(
                        user_id=idx,
                        user_name=self._generate_username(entity.name),
                        name=entity.name,
                        bio=f"{entity_type}: {entity.name}",
                        persona=entity.summary or "A participant in social discussions.",
                        source_entity_uuid=entity.uuid,
                        source_entity_type=entity_type,
                    )
                    # Update the output file with the fallback profile.
                    save_profiles_realtime()
        
        print(f"\n{'='*60}")
        print(f"Generated {len([p for p in profiles if p])} agent profiles.")
        print(f"{'='*60}\n")
        
        return profiles
    
    def _print_generated_profile(self, entity_name: str, entity_type: str, profile: OasisAgentProfile):
        """Print the complete profile as soon as it is generated."""
        separator = "-" * 70
        
        # Include the full profile without truncation.
        topics_str = ', '.join(profile.interested_topics) if profile.interested_topics else 'None'
        
        output_lines = [
            f"\n{separator}",
            t('progress.profileGenerated', name=entity_name, type=entity_type),
            f"{separator}",
            f"Username: {profile.user_name}",
            f"",
            f"[Bio]",
            f"{profile.bio}",
            f"",
            f"[Detailed persona]",
            f"{profile.persona}",
            f"",
            f"[Basic attributes]",
            f"Age: {profile.age} | Gender: {profile.gender} | MBTI: {profile.mbti}",
            f"Profession: {profile.profession} | Country: {profile.country}",
            f"Topics of interest: {topics_str}",
            separator
        ]
        
        output = "\n".join(output_lines)
        
        # Print the full profile once to avoid duplicate logging.
        print(output)
    
    def save_profiles(
        self,
        profiles: List[OasisAgentProfile],
        file_path: str,
        platform: str = "reddit"
    ):
        """
        Save profiles using the selected platform's file format.
        
        OASIS platform formats:
        - Twitter: CSV format
        - Reddit: JSON format
        
        Args:
            profiles: List of profiles
            file_path: Output file path
            platform: Platform ("reddit" or "twitter")
        """
        if platform == "twitter":
            self._save_twitter_csv(profiles, file_path)
        else:
            self._save_reddit_json(profiles, file_path)
    
    def _save_twitter_csv(self, profiles: List[OasisAgentProfile], file_path: str):
        """
        Save Twitter profiles in the CSV format required by OASIS.

        Required OASIS Twitter CSV fields:
        - user_id: Sequential user ID starting at 0 in CSV order
        - name: Real name
        - username: System username
        - user_char: Detailed persona supplied to the model to guide agent behavior
        - description: Short public bio shown on the user's profile

        How OASIS uses the persona and bio:
        - user_char: System prompt content that guides the agent's thinking and actions.
        - description: Public bio visible to other users.
        """
        import csv
        
        # Ensure the file extension is .csv.
        if not file_path.endswith('.csv'):
            file_path = file_path.replace('.json', '.csv')
        
        with open(file_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.writer(f)
            
            # Write the OASIS header.
            headers = ['user_id', 'name', 'username', 'user_char', 'description']
            writer.writerow(headers)
            
            # Write data rows.
            for idx, profile in enumerate(profiles):
                # Combine the bio and persona for the model's system prompt.
                user_char = profile.bio
                if profile.persona and profile.persona != profile.bio:
                    user_char = f"{profile.bio} {profile.persona}"
                # Replace line breaks with spaces for CSV.
                user_char = user_char.replace('\n', ' ').replace('\r', ' ')
                
                # Use the short bio as the public description.
                description = profile.bio.replace('\n', ' ').replace('\r', ' ')
                
                row = [
                    idx,                    # user_id: Sequential ID starting at 0
                    profile.name,           # name: Real name
                    profile.user_name,      # username: System username
                    user_char,              # user_char: Full persona for the model
                    description             # description: Short public bio
                ]
                writer.writerow(row)
        
        logger.info(f"Saved {len(profiles)} Twitter profiles to {file_path} (OASIS CSV format)")
    
    def _normalize_gender(self, gender: Optional[str]) -> str:
        """
        Normalize gender to the English values expected by OASIS.
        
        OASIS values: male, female, other
        """
        if not gender:
            return "other"
        
        gender_lower = gender.lower().strip()
        
        # Recognize legacy Chinese input.
        gender_map = {
            "男": "male",
            "女": "female",
            "机构": "other",
            "其他": "other",
            # Canonical English values
            "male": "male",
            "female": "female",
            "other": "other",
        }
        
        return gender_map.get(gender_lower, "other")
    
    def _save_reddit_json(self, profiles: List[OasisAgentProfile], file_path: str):
        """
        Save Reddit profiles in JSON format.

        Use the same format as to_reddit_format() so OASIS can read the profiles.
        Include user_id because OASIS matches profiles by ID in agent_graph.get_agent().

        Required fields:
        - user_id: Integer user ID matching poster_agent_id in initial_posts
        - username: Username
        - name: Display name
        - bio: Short bio
        - persona: Detailed persona
        - age: Age (integer)
        - gender: "male", "female", or "other"
        - mbti: MBTI type
        - country: Country
        """
        data = []
        for idx, profile in enumerate(profiles):
            # Use the same format as to_reddit_format().
            item = {
                "user_id": profile.user_id if profile.user_id is not None else idx,  # OASIS requires user_id.
                "username": profile.user_name,
                "name": profile.name,
                "bio": profile.bio[:150],
                "persona": profile.persona,
                "karma": profile.karma if profile.karma else 1000,
                "created_at": profile.created_at,
                # Supply defaults for required OASIS fields.
                "age": profile.age if profile.age else 30,
                "gender": self._normalize_gender(profile.gender),
                "mbti": profile.mbti if profile.mbti else "ISTJ",
                "country": profile.country if profile.country else "China",
            }
            
            # Optional fields
            if profile.profession:
                item["profession"] = profile.profession
            if profile.interested_topics:
                item["interested_topics"] = profile.interested_topics
            
            data.append(item)
        
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        
        logger.info(f"Saved {len(profiles)} Reddit profiles to {file_path} (JSON with user_id)")
    
    # Keep the old method name for backward compatibility.
    def save_profiles_to_json(
        self,
        profiles: List[OasisAgentProfile],
        file_path: str,
        platform: str = "reddit"
    ):
        """Deprecated. Use save_profiles() instead."""
        logger.warning("save_profiles_to_json is deprecated. Use save_profiles instead.")
        self.save_profiles(profiles, file_path, platform)
