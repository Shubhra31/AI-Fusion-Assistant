# Application Global Variables
# Shared settings for the add-in (package-local config).

import os

# Debug logging flag
DEBUG = True

# Add-in identity
ADDIN_NAME = os.path.basename(os.path.dirname(__file__))
COMPANY_NAME = 'ACME'

# Palettes
sample_palette_id = f'{COMPANY_NAME}_{ADDIN_NAME}_palette'

# ------------------ OPENAI AI SETTINGS ------------------

# Secure API key configuration
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")

OPENAI_MODEL = "gpt-4o-mini"
API_TIMEOUT_SEC = 25

if not OPENAI_API_KEY:
    print("WARNING: OPENAI_API_KEY not found!")