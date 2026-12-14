"""Process profile. Never fall back from an online failure to demo output."""

import os

OFFLINE = os.environ.get("SCHOLAR_OFFLINE") == "1"
