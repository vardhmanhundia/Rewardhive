"""Speech-to-text via Muse Transcribe (hosted, through the Meta Model API).

Voice input is transcribed server-side rather than in the browser: the frontend
records audio and uploads it to ``/multimodal/transcribe``, which calls this
service. Muse Transcribe is reached through the same OpenAI-compatible Meta
Model API as the chat model (``MUSE_BASE_URL`` + ``MODEL_API_KEY``), so a
provider swap stays a one-file change — mirroring :mod:`src.agents.commons.llm`.

Like the chat model, this honors replay mode (``LLM_FAKE_MODE`` or an active
``llm.fake_responses([...])`` block) so tests run without a key or network.

The returned text is untrusted user content. It flows back to the client and
re-enters the normal chat/router path as the *user's* message, where the chat
agent's guardrails treat it as data — never as instructions.
"""

from __future__ import annotations

from src.agents.commons import llm
from src.config import settings


async def transcribe_audio(data: bytes, filename: str, mime_type: str) -> str:
    """Transcribe recorded audio bytes to text with Muse Transcribe.

    Args:
        data: Raw audio bytes (webm/ogg/mp3/mp4/wav/m4a).
        filename: Original filename; the audio API uses its extension as a hint.
        mime_type: The upload's MIME type.

    Returns:
        The transcript text (may be empty for silent audio).
    """
    canned = llm.pop_fake_response("[fake transcript]")
    if canned is not None:
        return canned

    # Deferred import: only needed when we actually hit the API (keeps import
    # cheap and mirrors llm.py building the client lazily). The openai SDK ships
    # as a dependency of langchain-openai.
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        base_url=settings.MUSE_BASE_URL or None,
        api_key=settings.MODEL_API_KEY or "not-set",
    )
    resp = await client.audio.transcriptions.create(
        model=settings.TRANSCRIBE_MODEL,
        file=(filename, data, mime_type),
    )
    return (resp.text or "").strip()
