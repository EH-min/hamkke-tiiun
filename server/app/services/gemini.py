import os
from functools import lru_cache

from google import genai


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    project = os.getenv("GCP_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project:
        raise RuntimeError("GCP_PROJECT is not set")
    location = os.getenv("GEMINI_LOCATION") or os.getenv("GOOGLE_CLOUD_LOCATION", "global")
    return genai.Client(enterprise=True, project=project, location=location)
