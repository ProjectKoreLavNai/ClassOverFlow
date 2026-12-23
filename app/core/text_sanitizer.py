import re
import unicodedata


def sanitize_academic_text(text: str, limit: int) -> str:
    text = unicodedata.normalize("NFKC", text or "")

    text = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?i)\b(?:https?://|ftp://|www\.)[^\s<>\"]+", "[REDACTED]", text)
    text = re.sub(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]+\b", "[REDACTED]", text)
    text = re.sub(
        r"(?i)\b(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|secret|otp|jwt)\b\s*[:=\-]?\s*[^\s,;]+",
        "[REDACTED]",
        text,
    )
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b", "[REDACTED]", text)
    text = re.sub(r"(?i)\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b", "[REDACTED]", text)
    text = re.sub(r"\b\d{3}-\d{2}-\d{4}\b", "[REDACTED]", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[REDACTED]", text)
    text = re.sub(r"(?:\+?\d[\d\-\s().]{7,}\d)", "[REDACTED]", text)

    text = re.sub(
        r"(?i)\b(?:student|teacher|instructor|author|creator|created\s+by|submitted\s+by|"
        r"full\s*name|first\s*name|last\s*name|name|registration(?:\s+number)?|student\s*id|"
        r"roll(?:\s+)?no\.?|national\s*id|passport\s*(?:no\.?|number)?|phone(?:\s+number)?|"
        r"mobile(?:\s+number)?|address|date\s+of\s+birth|dob)\b"
        r"\s*(?:[:\-]|\s)\s*[^\n,;]+",
        "[REDACTED]",
        text,
    )
    text = re.sub(
        r"\b(?:ID|ROLL|REG(?:ISTRATION)?|SSN|PASSPORT)[-:\s]*[A-Z0-9/-]{3,}\b",
        "[REDACTED]",
        text,
        flags=re.IGNORECASE,
    )

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:limit]
