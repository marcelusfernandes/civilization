"""
Civilization backend entry point
"""

import os
import sys

# Configure UTF-8 before imports so Windows consoles display Unicode correctly.
if sys.platform == 'win32':
    # Set the environment variable to enable Python UTF-8 mode.
    os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
    # Reconfigure standard output streams for UTF-8.
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# Add the project root to the import path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app
from app.config import Config


def main():
    """Run the backend."""
    # Validate configuration.
    errors = Config.validate()
    if errors:
        print("Configuration error:")
        for err in errors:
            print(f"  - {err}")
        print("\nCheck the configuration in your .env file.")
        sys.exit(1)
    
    # Create the application.
    app = create_app()
    
    # Read runtime configuration.
    host = os.environ.get('FLASK_HOST', '0.0.0.0')
    port = int(os.environ.get('FLASK_PORT', 5001))
    debug = Config.DEBUG
    
    # Start the server.
    app.run(host=host, port=port, debug=debug, threaded=True)


if __name__ == '__main__':
    main()

