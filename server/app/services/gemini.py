import os
from functools import lru_cache

from google import genai


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    project = os.getenv("GCP_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
    if not project:
        raise RuntimeError("GCP_PROJECT is not set")
    location = os.getenv("GEMINI_LOCATION", "").strip()
    if not location:
        raise RuntimeError("GEMINI_LOCATION is not set")
    return genai.Client(enterprise=True, project=project, location=location)
