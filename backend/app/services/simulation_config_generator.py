"""
Simulation configuration generator.
Use an LLM to generate detailed parameters from the simulation objective, source text, and graph information.
Generate the full configuration without manual parameter entry.

Generate the configuration in stages to avoid oversized responses:
1. Generate the time configuration.
2. Generate the event configuration.
3. Generate agent configurations in batches.
4. Generate platform settings.
"""

import json
import math
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass, field, asdict
from datetime import datetime

from openai import OpenAI

from ..config import Config
from ..utils.logger import get_logger
from ..utils.locale import get_language_instruction, t
from ..utils.openai_chat_compat import create_chat_completion, extract_chat_completion_text
from .entity_reader import EntityNode

logger = get_logger('civilization.simulation_config')

# Default daily schedule in Beijing time.
CHINA_TIMEZONE_CONFIG = {
    # Overnight hours with almost no activity
    "dead_hours": [0, 1, 2, 3, 4, 5],
    # Morning hours with rising activity
    "morning_hours": [6, 7, 8],
    # Working hours
    "work_hours": [9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
    # Evening peak activity
    "peak_hours": [19, 20, 21, 22],
    # Late evening decline
    "night_hours": [23],
    # Activity multipliers
    "activity_multipliers": {
        "dead": 0.05,      # Almost no activity overnight
        "morning": 0.4,    # Rising activity in the morning
        "work": 0.7,       # Moderate activity during working hours
        "peak": 1.5,       # Evening peak
        "night": 0.5       # Late evening decline
    }
}


@dataclass
class AgentActivityConfig:
    """Activity settings for a single agent."""
    agent_id: int
    entity_uuid: str
    entity_name: str
    entity_type: str
    
    # Activity on a scale from 0.0 to 1.0
    activity_level: float = 0.5  # Overall activity
    
    # Expected posts and comments per hour
    posts_per_hour: float = 1.0
    comments_per_hour: float = 2.0
    
    # Active hours in 24-hour format (0–23)
    active_hours: List[int] = field(default_factory=lambda: list(range(8, 23)))
    
    # Response delay to trending events, in simulated minutes
    response_delay_min: int = 5
    response_delay_max: int = 60
    
    # Sentiment from -1.0 (negative) to 1.0 (positive)
    sentiment_bias: float = 0.0
    
    # Position on a specific topic
    stance: str = "neutral"  # supportive, opposing, neutral, observer
    
    # Influence weight affects the chance that other agents see a post.
    influence_weight: float = 1.0


@dataclass  
class TimeSimulationConfig:
    """Time settings based on a daily schedule in China."""
    # Total duration in simulated hours
    total_simulation_hours: int = 72  # Default to 72 simulated hours (3 days).
    
    # Simulated minutes per round, defaulting to 60 to speed up the simulation
    minutes_per_round: int = 60
    
    # Range of agent counts activated each hour
    agents_per_hour_min: int = 5
    agents_per_hour_max: int = 20
    
    # Peak hours in China (19:00–22:00)
    peak_hours: List[int] = field(default_factory=lambda: [19, 20, 21, 22])
    peak_activity_multiplier: float = 1.5
    
    # Overnight hours with almost no activity (00:00–05:00)
    off_peak_hours: List[int] = field(default_factory=lambda: [0, 1, 2, 3, 4, 5])
    off_peak_activity_multiplier: float = 0.05  # Minimal activity overnight
    
    # Morning hours
    morning_hours: List[int] = field(default_factory=lambda: [6, 7, 8])
    morning_activity_multiplier: float = 0.4
    
    # Working hours
    work_hours: List[int] = field(default_factory=lambda: [9, 10, 11, 12, 13, 14, 15, 16, 17, 18])
    work_activity_multiplier: float = 0.7


@dataclass
class EventConfig:
    """Event settings."""
    # Events that trigger the start of the simulation
    initial_posts: List[Dict[str, Any]] = field(default_factory=list)
    
    # Events triggered at scheduled times
    scheduled_events: List[Dict[str, Any]] = field(default_factory=list)
    
    # Trending topic keywords
    hot_topics: List[str] = field(default_factory=list)
    
    # Direction of public discussion
    narrative_direction: str = ""


@dataclass
class PlatformConfig:
    """Platform-specific settings."""
    platform: str  # twitter or reddit
    
    # Recommendation weights
    recency_weight: float = 0.4  # Recency
    popularity_weight: float = 0.3  # Popularity
    relevance_weight: float = 0.3  # Relevance
    
    # Interaction count that triggers viral spread
    viral_threshold: int = 10
    
    # Strength of clustering among similar views
    echo_chamber_strength: float = 0.5


@dataclass
class SimulationParameters:
    """Complete simulation configuration."""
    # Basic identifiers and objective
    simulation_id: str
    project_id: str
    graph_id: str
    simulation_requirement: str
    
    # Time settings
    time_config: TimeSimulationConfig = field(default_factory=TimeSimulationConfig)
    
    # Agent activity settings
    agent_configs: List[AgentActivityConfig] = field(default_factory=list)
    
    # Event settings
    event_config: EventConfig = field(default_factory=EventConfig)
    
    # Platform settings
    twitter_config: Optional[PlatformConfig] = None
    reddit_config: Optional[PlatformConfig] = None
    
    # LLM settings
    llm_model: str = ""
    llm_base_url: str = ""
    
    # Generation metadata
    generated_at: str = field(default_factory=lambda: datetime.now().isoformat())
    generation_reasoning: str = ""  # Explanation from the LLM
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to a dictionary."""
        time_dict = asdict(self.time_config)
        return {
            "simulation_id": self.simulation_id,
            "project_id": self.project_id,
            "graph_id": self.graph_id,
            "simulation_requirement": self.simulation_requirement,
            "time_config": time_dict,
            "agent_configs": [asdict(a) for a in self.agent_configs],
            "event_config": asdict(self.event_config),
            "twitter_config": asdict(self.twitter_config) if self.twitter_config else None,
            "reddit_config": asdict(self.reddit_config) if self.reddit_config else None,
            "llm_model": self.llm_model,
            "llm_base_url": self.llm_base_url,
            "generated_at": self.generated_at,
            "generation_reasoning": self.generation_reasoning,
        }
    
    def to_json(self, indent: int = 2) -> str:
        """Serialize to a JSON string."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)


class SimulationConfigGenerator:
    """
    Simulation configuration generator.
    
    Use an LLM to analyze the simulation objective, source text, and graph entities
    and produce a suitable simulation configuration.
    
    Generation stages:
    1. Generate lightweight time and event settings.
    2. Generate agent settings in batches of 10–20.
    3. Generate platform settings.
    """
    
    # Maximum context length, in characters
    MAX_CONTEXT_LENGTH = 50000
    # Number of agents per batch
    AGENTS_PER_BATCH = 15
    
    # Per-stage context and summary limits, in characters, and entity display count
    TIME_CONFIG_CONTEXT_LENGTH = 10000   # Time settings
    EVENT_CONFIG_CONTEXT_LENGTH = 8000   # Event settings
    ENTITY_SUMMARY_LENGTH = 300          # Entity summary
    AGENT_SUMMARY_LENGTH = 300           # Entity summary for agent settings
    ENTITIES_PER_TYPE_DISPLAY = 20       # Number of displayed entities per type
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model_name: Optional[str] = None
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
    
    def generate_config(
        self,
        simulation_id: str,
        project_id: str,
        graph_id: str,
        simulation_requirement: str,
        document_text: str,
        entities: List[EntityNode],
        enable_twitter: bool = True,
        enable_reddit: bool = True,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
    ) -> SimulationParameters:
        """
        Generate the complete simulation configuration in stages.
        
        Args:
            simulation_id: Simulation ID
            project_id: Project ID
            graph_id: Graph ID
            simulation_requirement: Simulation objective
            document_text: Original source text
            entities: Filtered list of entities
            enable_twitter: Whether to enable Twitter
            enable_reddit: Whether to enable Reddit
            progress_callback: Progress callback (current_step, total_steps, message)
            
        Returns:
            SimulationParameters: Complete simulation parameters
        """
        logger.info(f"Generating simulation configuration: simulation_id={simulation_id}, entities={len(entities)}")
        
        # Count the generation steps.
        num_batches = math.ceil(len(entities) / self.AGENTS_PER_BATCH)
        total_steps = 3 + num_batches  # Time, events, agent batches, and platforms
        current_step = 0
        
        def report_progress(step: int, message: str):
            nonlocal current_step
            current_step = step
            if progress_callback:
                progress_callback(step, total_steps, message)
            logger.info(f"[{step}/{total_steps}] {message}")
        
        # Build the shared context.
        context = self._build_context(
            simulation_requirement=simulation_requirement,
            document_text=document_text,
            entities=entities
        )
        
        reasoning_parts = []
        
        # Generate time settings.
        report_progress(1, t('progress.generatingTimeConfig'))
        num_entities = len(entities)
        time_config_result = self._generate_time_config(context, num_entities)
        time_config = self._parse_time_config(time_config_result, num_entities)
        reasoning_parts.append(f"{t('progress.timeConfigLabel')}: {time_config_result.get('reasoning', t('common.success'))}")
        
        # Generate event settings.
        report_progress(2, t('progress.generatingEventConfig'))
        event_config_result = self._generate_event_config(context, simulation_requirement, entities)
        event_config = self._parse_event_config(event_config_result)
        reasoning_parts.append(f"{t('progress.eventConfigLabel')}: {event_config_result.get('reasoning', t('common.success'))}")
        
        # Generate agent activity settings in batches.
        all_agent_configs = []
        for batch_idx in range(num_batches):
            start_idx = batch_idx * self.AGENTS_PER_BATCH
            end_idx = min(start_idx + self.AGENTS_PER_BATCH, len(entities))
            batch_entities = entities[start_idx:end_idx]
            
            report_progress(
                3 + batch_idx,
                t('progress.generatingAgentConfig', start=start_idx + 1, end=end_idx, total=len(entities))
            )
            
            batch_configs = self._generate_agent_configs_batch(
                context=context,
                entities=batch_entities,
                start_idx=start_idx,
                simulation_requirement=simulation_requirement
            )
            all_agent_configs.extend(batch_configs)
        
        reasoning_parts.append(t('progress.agentConfigResult', count=len(all_agent_configs)))
        
        # Assign authors to initial posts.
        logger.info("Assigning agents to author initial posts")
        event_config = self._assign_initial_post_agents(event_config, all_agent_configs)
        assigned_count = len([p for p in event_config.initial_posts if p.get("poster_agent_id") is not None])
        reasoning_parts.append(t('progress.postAssignResult', count=assigned_count))
        
        # Generate platform settings.
        report_progress(total_steps, t('progress.generatingPlatformConfig'))
        twitter_config = None
        reddit_config = None
        
        if enable_twitter:
            twitter_config = PlatformConfig(
                platform="twitter",
                recency_weight=0.4,
                popularity_weight=0.3,
                relevance_weight=0.3,
                viral_threshold=10,
                echo_chamber_strength=0.5
            )
        
        if enable_reddit:
            reddit_config = PlatformConfig(
                platform="reddit",
                recency_weight=0.3,
                popularity_weight=0.4,
                relevance_weight=0.3,
                viral_threshold=15,
                echo_chamber_strength=0.6
            )
        
        # Assemble the full configuration.
        params = SimulationParameters(
            simulation_id=simulation_id,
            project_id=project_id,
            graph_id=graph_id,
            simulation_requirement=simulation_requirement,
            time_config=time_config,
            agent_configs=all_agent_configs,
            event_config=event_config,
            twitter_config=twitter_config,
            reddit_config=reddit_config,
            llm_model=self.model_name,
            llm_base_url=self.base_url,
            generation_reasoning=" | ".join(reasoning_parts)
        )
        
        logger.info(f"Simulation configuration complete: {len(params.agent_configs)} agent configurations")
        
        return params
    
    def _build_context(
        self,
        simulation_requirement: str,
        document_text: str,
        entities: List[EntityNode]
    ) -> str:
        """Build the model context within the character limit."""
        
        # Summarize the entities.
        entity_summary = self._summarize_entities(entities)
        
        # Build the context.
        context_parts = [
            f"## Simulation objective\n{simulation_requirement}",
            f"\n## Entity information ({len(entities)} entities)\n{entity_summary}",
        ]
        
        current_length = sum(len(p) for p in context_parts)
        remaining_length = self.MAX_CONTEXT_LENGTH - current_length - 500  # Leave a 500-character buffer.
        
        if remaining_length > 0 and document_text:
            doc_text = document_text[:remaining_length]
            if len(document_text) > remaining_length:
                doc_text += "\n...(Source text truncated)"
            context_parts.append(f"\n## Source material\n{doc_text}")
        
        return "\n".join(context_parts)
    
    def _summarize_entities(self, entities: List[EntityNode]) -> str:
        """Summarize the entities."""
        lines = []
        
        # Group entities by type.
        by_type: Dict[str, List[EntityNode]] = {}
        for e in entities:
            t = e.get_entity_type() or "Unknown"
            if t not in by_type:
                by_type[t] = []
            by_type[t].append(e)
        
        for entity_type, type_entities in by_type.items():
            lines.append(f"\n### {entity_type} ({len(type_entities)} entities)")
            # Respect the configured entity count and summary length.
            display_count = self.ENTITIES_PER_TYPE_DISPLAY
            summary_len = self.ENTITY_SUMMARY_LENGTH
            for e in type_entities[:display_count]:
                summary_preview = (e.summary[:summary_len] + "...") if len(e.summary) > summary_len else e.summary
                lines.append(f"- {e.name}: {summary_preview}")
            if len(type_entities) > display_count:
                lines.append(f"  ... and {len(type_entities) - display_count} more")
        
        return "\n".join(lines)
    
    def _call_llm_with_retry(self, prompt: str, system_prompt: str) -> Dict[str, Any]:
        """Call the LLM with retries and JSON repair."""
        import re
        
        max_attempts = 3
        last_error = None
        
        for attempt in range(max_attempts):
            try:
                response = create_chat_completion(
                    self.client,
                    model=self.model_name,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.7 - (attempt * 0.1),  # Lower the temperature on each retry.
                    # Let the provider choose its output token limit.
                )
                
                content = extract_chat_completion_text(response)
                finish_reason = response.choices[0].finish_reason
                
                # Check whether the response was truncated.
                if finish_reason == 'length':
                    logger.warning(f"LLM output was truncated (attempt {attempt+1})")
                    content = self._fix_truncated_json(content)
                
                # Parse the JSON response.
                try:
                    return json.loads(content)
                except json.JSONDecodeError as e:
                    logger.warning(f"JSON parsing failed (attempt {attempt+1}): {str(e)[:80]}")
                    
                    # Attempt to repair the JSON.
                    fixed = self._try_fix_config_json(content)
                    if fixed:
                        return fixed
                    
                    last_error = e
                    
            except Exception as e:
                logger.warning(f"LLM request failed (attempt {attempt+1}): {str(e)[:80]}")
                last_error = e
                import time
                time.sleep(2 * (attempt + 1))
        
        raise last_error or Exception("LLM request failed")
    
    def _fix_truncated_json(self, content: str) -> str:
        """Repair truncated JSON."""
        content = content.strip()
        
        # Count unclosed brackets and braces.
        open_braces = content.count('{') - content.count('}')
        open_brackets = content.count('[') - content.count(']')
        
        # Check for an unclosed string.
        if content and content[-1] not in '",}]':
            content += '"'
        
        # Close brackets and braces.
        content += ']' * open_brackets
        content += '}' * open_braces
        
        return content
    
    def _try_fix_config_json(self, content: str) -> Optional[Dict[str, Any]]:
        """Attempt to repair malformed configuration JSON."""
        import re
        
        # Repair truncation.
        content = self._fix_truncated_json(content)
        
        # Extract the JSON portion.
        json_match = re.search(r'\{[\s\S]*\}', content)
        if json_match:
            json_str = json_match.group()
            
            # Remove line breaks inside strings.
            def fix_string(match):
                s = match.group(0)
                s = s.replace('\n', ' ').replace('\r', ' ')
                s = re.sub(r'\s+', ' ', s)
                return s
            
            json_str = re.sub(r'"[^"\\]*(?:\\.[^"\\]*)*"', fix_string, json_str)
            
            try:
                return json.loads(json_str)
            except:
                # Try removing all control characters.
                json_str = re.sub(r'[\x00-\x1f\x7f-\x9f]', ' ', json_str)
                json_str = re.sub(r'\s+', ' ', json_str)
                try:
                    return json.loads(json_str)
                except:
                    pass
        
        return None
    
    def _generate_time_config(self, context: str, num_entities: int) -> Dict[str, Any]:
        """Generate time settings."""
        # Use the configured context character limit.
        context_truncated = context[:self.TIME_CONFIG_CONTEXT_LENGTH]
        
        # Cap the maximum at 80% of the agent count.
        max_agents_allowed = max(1, int(num_entities * 0.9))
        
        prompt = f"""Generate a time configuration for the simulation described below.

{context_truncated}

## Task
Return the time configuration as JSON.

### Reference schedule
- Infer the target audience's time zone and daily habits from the scenario. Use this UTC+8 schedule as a reference.
- 00:00–05:00: Almost no activity (multiplier 0.05)
- 06:00–08:00: Rising morning activity (multiplier 0.4)
- 09:00–18:00: Moderate activity during working hours (multiplier 0.7)
- 19:00–22:00: Peak activity (multiplier 1.5)
- From 23:00: Tapering activity (multiplier 0.5)
- Activity typically starts low overnight, rises in the morning, stays moderate through working hours, and peaks in the evening.
- Adjust the reference hours to reflect the event and the participating groups.
   - For example, students may peak at 21:00–23:00, media outlets may be active all day, and government agencies may post only during working hours.
   - Breaking news can prompt late-night discussion. Shorten off_peak_hours if appropriate.

### Return JSON without Markdown

Example:
{{
    "total_simulation_hours": 72,
    "minutes_per_round": 60,
    "agents_per_hour_min": 5,
    "agents_per_hour_max": 50,
    "peak_hours": [19, 20, 21, 22],
    "off_peak_hours": [0, 1, 2, 3, 4, 5],
    "morning_hours": [6, 7, 8],
    "work_hours": [9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
    "reasoning": "Explanation of the time settings for this event"
}}

Fields:
- total_simulation_hours (int): Total duration from 24 to 168 hours. Use shorter durations for breaking news and longer durations for ongoing topics.
- minutes_per_round (int): Round duration from 30 to 120 minutes. The recommended value is 60.
- agents_per_hour_min (int): Minimum number of agents activated each hour, from 1 to {max_agents_allowed}.
- agents_per_hour_max (int): Maximum number of agents activated each hour, from 1 to {max_agents_allowed}.
- peak_hours (array of int): Peak hours adjusted for the participating groups.
- off_peak_hours (array of int): Quiet hours, typically overnight.
- morning_hours (array of int): Morning hours.
- work_hours (array of int): Working hours.
- reasoning (string): Briefly explain the chosen settings."""

        system_prompt = "You are a social media simulation expert. Return JSON only. Match the time settings to the target audience's daily habits."
        system_prompt = f"{system_prompt}\n\n{get_language_instruction()}"

        try:
            return self._call_llm_with_retry(prompt, system_prompt)
        except Exception as e:
            logger.warning(f"Time configuration request failed: {e}. Using the default settings.")
            return self._get_default_time_config(num_entities)
    
    def _get_default_time_config(self, num_entities: int) -> Dict[str, Any]:
        """Return the default time settings based on daily habits in China."""
        return {
            "total_simulation_hours": 72,
            "minutes_per_round": 60,  # Use one hour per round to advance time faster.
            "agents_per_hour_min": max(1, num_entities // 15),
            "agents_per_hour_max": max(5, num_entities // 5),
            "peak_hours": [19, 20, 21, 22],
            "off_peak_hours": [0, 1, 2, 3, 4, 5],
            "morning_hours": [6, 7, 8],
            "work_hours": [9, 10, 11, 12, 13, 14, 15, 16, 17, 18],
            "reasoning": "Using the default schedule for China (one hour per round)."
        }
    
    def _parse_time_config(self, result: Dict[str, Any], num_entities: int) -> TimeSimulationConfig:
        """Parse time settings and cap hourly activation counts at the total agent count."""
        # Read the requested values.
        agents_per_hour_min = result.get("agents_per_hour_min", max(1, num_entities // 15))
        agents_per_hour_max = result.get("agents_per_hour_max", max(5, num_entities // 5))
        
        # Clamp values to the total agent count.
        if agents_per_hour_min > num_entities:
            logger.warning(f"Adjusted agents_per_hour_min ({agents_per_hour_min}) because it exceeded the total agent count ({num_entities})")
            agents_per_hour_min = max(1, num_entities // 10)
        
        if agents_per_hour_max > num_entities:
            logger.warning(f"Adjusted agents_per_hour_max ({agents_per_hour_max}) because it exceeded the total agent count ({num_entities})")
            agents_per_hour_max = max(agents_per_hour_min + 1, num_entities // 2)
        
        # Keep the minimum below the maximum.
        if agents_per_hour_min >= agents_per_hour_max:
            agents_per_hour_min = max(1, agents_per_hour_max // 2)
            logger.warning(f"Adjusted agents_per_hour_min to {agents_per_hour_min} because it was at least the maximum")
        
        return TimeSimulationConfig(
            total_simulation_hours=result.get("total_simulation_hours", 72),
            minutes_per_round=result.get("minutes_per_round", 60),  # Default to one hour per round.
            agents_per_hour_min=agents_per_hour_min,
            agents_per_hour_max=agents_per_hour_max,
            peak_hours=result.get("peak_hours", [19, 20, 21, 22]),
            off_peak_hours=result.get("off_peak_hours", [0, 1, 2, 3, 4, 5]),
            off_peak_activity_multiplier=0.05,  # Almost no activity overnight
            morning_hours=result.get("morning_hours", [6, 7, 8]),
            morning_activity_multiplier=0.4,
            work_hours=result.get("work_hours", list(range(9, 19))),
            work_activity_multiplier=0.7,
            peak_activity_multiplier=1.5
        )
    
    def _generate_event_config(
        self, 
        context: str, 
        simulation_requirement: str,
        entities: List[EntityNode]
    ) -> Dict[str, Any]:
        """Generate the event configuration."""
        
        # Collect available entity types for the model.
        entity_types_available = list(set(
            e.get_entity_type() or "Unknown" for e in entities
        ))
        
        # List representative names per type.
        type_examples = {}
        for e in entities:
            etype = e.get_entity_type() or "Unknown"
            if etype not in type_examples:
                type_examples[etype] = []
            if len(type_examples[etype]) < 3:
                type_examples[etype].append(e.name)
        
        type_info = "\n".join([
            f"- {t}: {', '.join(examples)}" 
            for t, examples in type_examples.items()
        ])
        
        # Use the configured context character limit.
        context_truncated = context[:self.EVENT_CONFIG_CONTEXT_LENGTH]
        
        prompt = f"""Generate an event configuration for the simulation described below.

Simulation objective: {simulation_requirement}

{context_truncated}

## Available entity types and examples
{type_info}

## Task
Return an event configuration as JSON:
- Extract keywords for trending topics.
- Describe the direction of the public discussion.
- Draft initial posts. Specify the poster_type for every post.

Choose poster_type from the exact entity types listed above so each post can be assigned to an appropriate agent.
For example, use Official or University for official statements, MediaOutlet for news, and Student for students' views.

Return JSON without Markdown:
{{
    "hot_topics": ["keyword 1", "keyword 2", ...],
    "narrative_direction": "<Direction of public discussion>",
    "initial_posts": [
        {{"content": "Post content", "poster_type": "Entity type from the available list"}},
        ...
    ],
    "reasoning": "<Brief explanation>"
}}"""

        system_prompt = "You are a public opinion analyst. Return JSON only. Each poster_type must exactly match an available entity type. Preserve supplied names and locations."
        system_prompt = f"{system_prompt}\n\n{get_language_instruction()}\nIMPORTANT: The 'poster_type' field value MUST be in English PascalCase exactly matching the available entity types. Only 'content', 'narrative_direction', 'hot_topics' and 'reasoning' fields should use the specified language."

        try:
            return self._call_llm_with_retry(prompt, system_prompt)
        except Exception as e:
            logger.warning(f"Event configuration request failed: {e}. Using the default settings.")
            return {
                "hot_topics": [],
                "narrative_direction": "",
                "initial_posts": [],
                "reasoning": "Using default settings"
            }
    
    def _parse_event_config(self, result: Dict[str, Any]) -> EventConfig:
        """Parse the event configuration."""
        return EventConfig(
            initial_posts=result.get("initial_posts", []),
            scheduled_events=[],
            hot_topics=result.get("hot_topics", []),
            narrative_direction=result.get("narrative_direction", "")
        )
    
    def _assign_initial_post_agents(
        self,
        event_config: EventConfig,
        agent_configs: List[AgentActivityConfig]
    ) -> EventConfig:
        """
        Assign an appropriate agent to author each initial post.
        
        Match each post's poster_type to the most appropriate agent_id.
        """
        if not event_config.initial_posts:
            return event_config
        
        # Index agents by entity type.
        agents_by_type: Dict[str, List[AgentActivityConfig]] = {}
        for agent in agent_configs:
            etype = agent.entity_type.lower()
            if etype not in agents_by_type:
                agents_by_type[etype] = []
            agents_by_type[etype].append(agent)
        
        # Accept aliases for types the model may return in different forms.
        type_aliases = {
            "official": ["official", "university", "governmentagency", "government"],
            "university": ["university", "official"],
            "mediaoutlet": ["mediaoutlet", "media"],
            "student": ["student", "person"],
            "professor": ["professor", "expert", "teacher"],
            "alumni": ["alumni", "person"],
            "organization": ["organization", "ngo", "company", "group"],
            "person": ["person", "student", "alumni"],
        }
        
        # Track which agents have been used per type to avoid reusing the same agent.
        used_indices: Dict[str, int] = {}
        
        updated_posts = []
        for post in event_config.initial_posts:
            poster_type = post.get("poster_type", "").lower()
            content = post.get("content", "")
            
            # Find a matching agent.
            matched_agent_id = None
            
            # 1. Match directly.
            if poster_type in agents_by_type:
                agents = agents_by_type[poster_type]
                idx = used_indices.get(poster_type, 0) % len(agents)
                matched_agent_id = agents[idx].agent_id
                used_indices[poster_type] = idx + 1
            else:
                # 2. Match an alias.
                for alias_key, aliases in type_aliases.items():
                    if poster_type in aliases or alias_key == poster_type:
                        for alias in aliases:
                            if alias in agents_by_type:
                                agents = agents_by_type[alias]
                                idx = used_indices.get(alias, 0) % len(agents)
                                matched_agent_id = agents[idx].agent_id
                                used_indices[alias] = idx + 1
                                break
                    if matched_agent_id is not None:
                        break
            
            # 3. Fall back to the most influential agent.
            if matched_agent_id is None:
                logger.warning(f"No agent matched type '{poster_type}'. Using the most influential agent.")
                if agent_configs:
                    # Sort by influence and select the highest.
                    sorted_agents = sorted(agent_configs, key=lambda a: a.influence_weight, reverse=True)
                    matched_agent_id = sorted_agents[0].agent_id
                else:
                    matched_agent_id = 0
            
            updated_posts.append({
                "content": content,
                "poster_type": post.get("poster_type", "Unknown"),
                "poster_agent_id": matched_agent_id
            })
            
            logger.info(f"Initial post assigned: poster_type='{poster_type}' -> agent_id={matched_agent_id}")
        
        event_config.initial_posts = updated_posts
        return event_config
    
    def _generate_agent_configs_batch(
        self,
        context: str,
        entities: List[EntityNode],
        start_idx: int,
        simulation_requirement: str
    ) -> List[AgentActivityConfig]:
        """Generate agent settings in a batch."""
        
        # Build the entity list using the configured summary length.
        entity_list = []
        summary_len = self.AGENT_SUMMARY_LENGTH
        for i, e in enumerate(entities):
            entity_list.append({
                "agent_id": start_idx + i,
                "entity_name": e.name,
                "entity_type": e.get_entity_type() or "Unknown",
                "summary": e.summary[:summary_len] if e.summary else ""
            })
        
        prompt = f"""Use the following information to generate social media activity settings for each entity.

Simulation objective: {simulation_requirement}

## Entity list
```json
{json.dumps(entity_list, ensure_ascii=False, indent=2)}
```

## Task
Generate activity settings for every entity:
- Match active hours to the target audience's habits. Adapt the following UTC+8 example to the scenario.
- **Official institutions** (University/GovernmentAgency): Low activity (0.1–0.3), working hours (09:00–17:00), slow responses (60–240 minutes), and high influence (2.5–3.0).
- **Media** (MediaOutlet): Moderate activity (0.4–0.6), active throughout the day (08:00–23:00), fast responses (5–30 minutes), and high influence (2.0–2.5).
- **Individuals** (Student/Person/Alumni): High activity (0.6–0.9), primarily in the evening (18:00–23:00), fast responses (1–15 minutes), and low influence (0.8–1.2).
- **Public figures and experts**: Moderate activity (0.4–0.6) and moderately high influence (1.5–2.0).

Return JSON without Markdown:
{{
    "agent_configs": [
        {{
            "agent_id": <must match the input>,
            "activity_level": <0.0-1.0>,
            "posts_per_hour": <posting frequency>,
            "comments_per_hour": <commenting frequency>,
            "active_hours": [<active hours, adapted from the reference schedule for China>],
            "response_delay_min": <minimum response delay in minutes>,
            "response_delay_max": <maximum response delay in minutes>,
            "sentiment_bias": <-1.0 to 1.0>,
            "stance": "<supportive/opposing/neutral/observer>",
            "influence_weight": <influence weight>
        }},
        ...
    ]
}}"""

        system_prompt = "You are a social media behavior analyst. Return JSON only. Match activity to the target audience's daily habits."
        system_prompt = f"{system_prompt}\n\n{get_language_instruction()}\nIMPORTANT: The 'stance' field value MUST be one of the English strings: 'supportive', 'opposing', 'neutral', 'observer'. All JSON field names and numeric values must remain unchanged. Only natural language text fields should use the specified language."

        try:
            result = self._call_llm_with_retry(prompt, system_prompt)
            llm_configs = {cfg["agent_id"]: cfg for cfg in result.get("agent_configs", [])}
        except Exception as e:
            logger.warning(f"Agent configuration request failed: {e}. Using rule-based settings.")
            llm_configs = {}
        
        # Build AgentActivityConfig objects.
        configs = []
        for i, entity in enumerate(entities):
            agent_id = start_idx + i
            cfg = llm_configs.get(agent_id, {})
            
            # Use rule-based settings for any agent omitted by the model.
            if not cfg:
                cfg = self._generate_agent_config_by_rule(entity)
            
            config = AgentActivityConfig(
                agent_id=agent_id,
                entity_uuid=entity.uuid,
                entity_name=entity.name,
                entity_type=entity.get_entity_type() or "Unknown",
                activity_level=cfg.get("activity_level", 0.5),
                posts_per_hour=cfg.get("posts_per_hour", 0.5),
                comments_per_hour=cfg.get("comments_per_hour", 1.0),
                active_hours=cfg.get("active_hours", list(range(9, 23))),
                response_delay_min=cfg.get("response_delay_min", 5),
                response_delay_max=cfg.get("response_delay_max", 60),
                sentiment_bias=cfg.get("sentiment_bias", 0.0),
                stance=cfg.get("stance", "neutral"),
                influence_weight=cfg.get("influence_weight", 1.0)
            )
            configs.append(config)
        
        return configs
    
    def _generate_agent_config_by_rule(self, entity: EntityNode) -> Dict[str, Any]:
        """Generate rule-based settings for one agent using a daily schedule in China."""
        entity_type = (entity.get_entity_type() or "Unknown").lower()
        
        if entity_type in ["university", "governmentagency", "ngo"]:
            # Official institutions: Working hours, low frequency, high influence
            return {
                "activity_level": 0.2,
                "posts_per_hour": 0.1,
                "comments_per_hour": 0.05,
                "active_hours": list(range(9, 18)),  # 9:00-17:59
                "response_delay_min": 60,
                "response_delay_max": 240,
                "sentiment_bias": 0.0,
                "stance": "neutral",
                "influence_weight": 3.0
            }
        elif entity_type in ["mediaoutlet"]:
            # Media: Active all day, moderate frequency, high influence
            return {
                "activity_level": 0.5,
                "posts_per_hour": 0.8,
                "comments_per_hour": 0.3,
                "active_hours": list(range(7, 24)),  # 7:00-23:59
                "response_delay_min": 5,
                "response_delay_max": 30,
                "sentiment_bias": 0.0,
                "stance": "observer",
                "influence_weight": 2.5
            }
        elif entity_type in ["professor", "expert", "official"]:
            # Experts and professors: Working hours and evenings, moderate frequency
            return {
                "activity_level": 0.4,
                "posts_per_hour": 0.3,
                "comments_per_hour": 0.5,
                "active_hours": list(range(8, 22)),  # 8:00-21:59
                "response_delay_min": 15,
                "response_delay_max": 90,
                "sentiment_bias": 0.0,
                "stance": "neutral",
                "influence_weight": 2.0
            }
        elif entity_type in ["student"]:
            # Students: Mainly evenings, high frequency
            return {
                "activity_level": 0.8,
                "posts_per_hour": 0.6,
                "comments_per_hour": 1.5,
                "active_hours": [8, 9, 10, 11, 12, 13, 18, 19, 20, 21, 22, 23],  # Mornings and evenings
                "response_delay_min": 1,
                "response_delay_max": 15,
                "sentiment_bias": 0.0,
                "stance": "neutral",
                "influence_weight": 0.8
            }
        elif entity_type in ["alumni"]:
            # Alumni: Mainly evenings
            return {
                "activity_level": 0.6,
                "posts_per_hour": 0.4,
                "comments_per_hour": 0.8,
                "active_hours": [12, 13, 19, 20, 21, 22, 23],  # Lunch break and evenings
                "response_delay_min": 5,
                "response_delay_max": 30,
                "sentiment_bias": 0.0,
                "stance": "neutral",
                "influence_weight": 1.0
            }
        else:
            # General public: Evening peak
            return {
                "activity_level": 0.7,
                "posts_per_hour": 0.5,
                "comments_per_hour": 1.2,
                "active_hours": [9, 10, 11, 12, 13, 18, 19, 20, 21, 22, 23],  # Daytime and evenings
                "response_delay_min": 2,
                "response_delay_max": 20,
                "sentiment_bias": 0.0,
                "stance": "neutral",
                "influence_weight": 1.0
            }
    

