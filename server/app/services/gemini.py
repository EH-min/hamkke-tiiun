import os
from functools import lru_cache

from google import genai


@lru_cache(maxsize=1)
def get_gemini_client() -> genai.Client:
    project = os.getenv("GCP_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("GEMINI_LOCATION", "").strip()
    if not project:
        raise RuntimeError("GCP_PROJECT is not configured")
    if not location:
        raise RuntimeError("GEMINI_LOCATION is not configured")
    return genai.Client(
        enterprise=True,
        project=project,
        location=location,
    )


def get_gemini_model() -> str:
    model = os.getenv("GEMINI_MODEL", "").strip()
    if not model:
        raise RuntimeError("GEMINI_MODEL is not configured")
    return model
