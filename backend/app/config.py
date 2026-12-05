"""\nConfiguration management.\nLoad configuration from the project root's .env file.\n"""

import os
from dotenv import load_dotenv

# Load the .env file from the project root.
# Path relative to this module: Civilization/.env.
project_root_env = os.path.join(os.path.dirname(__file__), '../../.env')

if os.path.exists(project_root_env):
    load_dotenv(project_root_env, override=True)
else:
    # Fall back to environment variables if the root .env file is missing, as in production.
    load_dotenv(override=True)


class Config:
    """Flask configuration."""
    
    # Flask configuration
    SECRET_KEY = os.environ.get('SECRET_KEY', 'civilization-secret-key')
    DEBUG = os.environ.get('FLASK_DEBUG', 'False').lower() == 'true'
    
    # Disable ASCII escaping to preserve Unicode in JSON.
    JSON_AS_ASCII = False
    
    # LLM configuration (OpenAI-compatible)
    LLM_API_KEY = os.environ.get('LLM_API_KEY')
    LLM_BASE_URL = os.environ.get('LLM_BASE_URL', 'https://api.openai.com/v1')
    LLM_MODEL_NAME = os.environ.get('LLM_MODEL_NAME', 'gpt-4o-mini')
    
    # Private Graphiti runtime. Compose overrides the loopback default.
    GRAPH_SERVICE_URL = os.environ.get('GRAPH_SERVICE_URL', 'http://127.0.0.1:8000')
    GRAPH_SERVICE_TOKEN = os.environ.get('GRAPH_SERVICE_TOKEN')
    GRAPH_SERVICE_TOKEN_FILE = os.environ.get('GRAPH_SERVICE_TOKEN_FILE')
    GRAPH_SERVICE_TIMEOUT = os.environ.get('GRAPH_SERVICE_TIMEOUT', '65')
    
    # File upload configuration
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB
    UPLOAD_FOLDER = os.path.join(os.path.dirname(__file__), '../uploads')
    ALLOWED_EXTENSIONS = {'pdf', 'md', 'txt', 'markdown'}
    
    # Text processing configuration
    DEFAULT_CHUNK_SIZE = 500  # Default chunk size
    DEFAULT_CHUNK_OVERLAP = 50  # Default chunk overlap
    
    # OASIS simulation configuration
    OASIS_DEFAULT_MAX_ROUNDS = int(os.environ.get('OASIS_DEFAULT_MAX_ROUNDS', '10'))
    OASIS_SIMULATION_DATA_DIR = os.path.join(os.path.dirname(__file__), '../uploads/simulations')
    
    # Available actions on the OASIS platforms
    OASIS_TWITTER_ACTIONS = [
        'CREATE_POST', 'LIKE_POST', 'REPOST', 'FOLLOW', 'DO_NOTHING', 'QUOTE_POST'
    ]
    OASIS_REDDIT_ACTIONS = [
        'LIKE_POST', 'DISLIKE_POST', 'CREATE_POST', 'CREATE_COMMENT',
        'LIKE_COMMENT', 'DISLIKE_COMMENT', 'SEARCH_POSTS', 'SEARCH_USER',
        'TREND', 'REFRESH', 'DO_NOTHING', 'FOLLOW', 'MUTE'
    ]
    
    # Report agent configuration
    REPORT_AGENT_MAX_TOOL_CALLS = int(os.environ.get('REPORT_AGENT_MAX_TOOL_CALLS', '5'))
    REPORT_AGENT_MAX_REFLECTION_ROUNDS = int(os.environ.get('REPORT_AGENT_MAX_REFLECTION_ROUNDS', '2'))
    REPORT_AGENT_TEMPERATURE = float(os.environ.get('REPORT_AGENT_TEMPERATURE', '0.5'))
    
    @classmethod
    def validate(cls) -> list[str]:
        """Validate required configuration."""
        errors: list[str] = []
        if not cls.LLM_API_KEY:
            errors.append("LLM_API_KEY is not configured")
        from .services.graph.client import GraphServiceClient, GraphServiceError

        try:
            GraphServiceClient.from_config({
                name: getattr(cls, name) for name in (
                    "GRAPH_SERVICE_URL", "GRAPH_SERVICE_TOKEN",
                    "GRAPH_SERVICE_TOKEN_FILE", "GRAPH_SERVICE_TIMEOUT",
                )
            })
        except GraphServiceError as error:
            errors.append(str(error))
        if cls.DEBUG:
            import warnings
            warnings.warn("Flask DEBUG mode is enabled. Do not use in production.", RuntimeWarning)
        return errors
