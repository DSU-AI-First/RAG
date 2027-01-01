"""Shared chat client: Gemini on Vertex AI when GOOGLE_GENAI_USE_VERTEXAI=true, NVIDIA otherwise.

Vertex AI exposes an OpenAI-compatible endpoint, so callers keep using the OpenAI SDK.
"""

import os

import google.auth
from google.auth.transport.requests import Request
from openai import OpenAI

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
GEMINI_MODEL = os.getenv("GEMINI_CHAT_MODEL", "google/gemini-3-flash-preview")
CLOUD_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def use_gemini() -> bool:
    """True when the service runs against Vertex AI (Cloud Run)."""
    return os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() == "true"


def google_token() -> tuple[str, str]:
    """Fresh access token and project for the runtime service account."""
    credentials, project = google.auth.default(scopes=[CLOUD_SCOPE])
    credentials.refresh(Request())
    return credentials.token, os.getenv("GOOGLE_CLOUD_PROJECT") or project


def chat_client() -> OpenAI:
    """A client for one request; not cached because Vertex tokens expire."""
    if use_gemini():
        token, project = google_token()
        # Chat models are served from "global" (embeddings use a regional location).
        location = os.getenv("GEMINI_CHAT_LOCATION", "global")
        host = "aiplatform.googleapis.com" if location == "global" else f"{location}-aiplatform.googleapis.com"
        return OpenAI(
            base_url=f"https://{host}/v1/projects/{project}/locations/{location}/endpoints/openapi",
            api_key=token,
        )
    api_key = os.getenv("NVIDIA_API_KEY")
    if not api_key:
        raise RuntimeError("NVIDIA_API_KEY is not set")
    return OpenAI(base_url=NVIDIA_BASE_URL, api_key=api_key)


def chat_model(nvidia_model: str) -> str:
    """Gemini on Vertex AI, or the given NVIDIA model when running locally."""
    return GEMINI_MODEL if use_gemini() else nvidia_model


def json_request(max_tokens: int) -> dict:
    """Request options for a JSON answer. Gemini gets JSON mode and room for its thinking tokens."""
    if use_gemini():
        return {"response_format": {"type": "json_object"}, "max_tokens": max(max_tokens, 4096)}
    return {"max_tokens": max_tokens}
