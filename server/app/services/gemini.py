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


def get_album_gemini_model() -> str:
    # 앨범 문구만 다른 모델을 쓸 수 있다(07-infra.md). 비어 있으면 기본 모델을 쓴다.
    return os.getenv("ALBUM_GEMINI_MODEL", "").strip() or get_gemini_model()
