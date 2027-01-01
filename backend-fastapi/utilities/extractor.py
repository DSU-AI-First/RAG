import base64
import json
from typing import Any

import pymupdf

from utilities.llm import chat_client, chat_model, use_gemini

PARSE_MODEL = "nvidia/nemotron-parse"
GEMINI_PARSE_PROMPT = (
    "Transcribe this document page to Markdown. Keep headings, paragraph breaks, lists "
    "and tables. Return only the transcription, with no commentary."
)


def _extract_text(value: Any) -> list[str]:
    if isinstance(value, dict):
        text = value.get("text")
        return [text] if isinstance(text, str) else []
    if isinstance(value, list):
        return [text for item in value for text in _extract_text(item)]
    return []


def extractor(pdf_content: bytes) -> str:
    """Render each page to an image and have a vision model transcribe it to Markdown."""
    if not pdf_content.startswith(b"%PDF-"):
        raise ValueError("Uploaded file is not a PDF")

    client = chat_client()  # Gemini on Vertex AI, or NVIDIA (Nemotron Parse) locally
    pages = []
    with pymupdf.open(stream=pdf_content, filetype="pdf") as document:
        for page in document:
            image = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False).tobytes("png")
            image_data = base64.b64encode(image).decode("ascii")
            content: list[dict[str, Any]] = [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{image_data}"}},
            ]
            if use_gemini():
                content.insert(0, {"type": "text", "text": GEMINI_PARSE_PROMPT})
            completion = client.chat.completions.create(
                model=chat_model(PARSE_MODEL),
                messages=[{"role": "user", "content": content}],
                temperature=0,
                max_tokens=8192 if use_gemini() else 4096,
                timeout=120,
            )
            pages.append(_page_text(completion.choices[0].message))

    return "\n\n".join(pages)


def _page_text(message: Any) -> str:
    """Text of one parsed page; Nemotron Parse may return it as a tool call instead."""
    if message.content is not None:
        return message.content
    if not message.tool_calls:
        raise RuntimeError("The parsing model returned no extracted text")
    parsed = json.loads(message.tool_calls[0].function.arguments)
    return "\n".join(_extract_text(parsed))


def simple_extractor(pdf_content: bytes) -> str:
    if not pdf_content.startswith(b"%PDF-"):
        raise ValueError("Uploaded file is not a PDF")

    with pymupdf.open(stream=pdf_content, filetype="pdf") as document:
        pages = [page.get_text().strip() for page in document]

    text = "\n\n".join(page for page in pages if page)
    if not text:
        raise ValueError("PDF contains no selectable text")

    return text
