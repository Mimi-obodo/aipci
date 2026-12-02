"""PII redaction, applied *before* a trace is written.

The stored case input is a hash. The only remaining place personal data could
survive is free text produced by agents (questions, answers, reasons). This
module removes it before the serialised trace is handed to the audit chain.

Categories covered, as required: BSN, IBAN, email address, full name present in
input metadata, postal address/postcode, and date of birth.

Tokens are stable (``[REDACTED:BSN]``) so that a trace remains readable and so
that an examiner can see *that* a category was removed without seeing the value.
"""

from __future__ import annotations

import re
from typing import Any, Optional

TOKEN_BSN = "[REDACTED:BSN]"
TOKEN_IBAN = "[REDACTED:IBAN]"
TOKEN_EMAIL = "[REDACTED:EMAIL]"
TOKEN_NAME = "[REDACTED:NAME]"
TOKEN_ADDRESS = "[REDACTED:ADDRESS]"
TOKEN_DOB = "[REDACTED:DOB]"

_KEY_CATEGORY_TOKENS = {
    "bsn": TOKEN_BSN,
    "burgerservicenummer": TOKEN_BSN,
    "social_security_number": TOKEN_BSN,
    "iban": TOKEN_IBAN,
    "bank_account": TOKEN_IBAN,
    "email": TOKEN_EMAIL,
    "e_mail": TOKEN_EMAIL,
    "email_address": TOKEN_EMAIL,
    "name": TOKEN_NAME,
    "full_name": TOKEN_NAME,
    "worker_name": TOKEN_NAME,
    "employee_name": TOKEN_NAME,
    "postal_address": TOKEN_ADDRESS,
    "address": TOKEN_ADDRESS,
    "adres": TOKEN_ADDRESS,
    "woonadres": TOKEN_ADDRESS,
    "date_of_birth": TOKEN_DOB,
    "dob": TOKEN_DOB,
    "geboortedatum": TOKEN_DOB,
}

# Order matters: e-mail and IBAN contain digits/letters that the BSN pattern
# could otherwise partially consume. Each replacement leaves a token, and a
# token cannot be re-matched by the later patterns.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")
_BSN_RE = re.compile(r"\b\d{9}\b")
_BSN_FORMATTED_RE = re.compile(r"\b\d{3}[.\s]\d{3}[.\s]\d{3}\b")
_DOB_NUMERIC_RE = re.compile(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\b")
_DOB_LABELLED_RE = re.compile(
    r"(?i)\b(?:date of birth|geboortedatum|dob|born)\b[^\d]{0,12}"
    r"(\d{4}-\d{2}-\d{2})"
)
_POSTCODE_RE = re.compile(r"\b\d{4}\s?[A-Z]{2}\b")


def category_token_for_key(key: str) -> Optional[str]:
    return _KEY_CATEGORY_TOKENS.get(key.strip().lower())


def _replace_metadata_values(text: str, metadata: dict[str, str]) -> str:
    # Longest values first: a full address contains a postcode, and replacing
    # the address as a unit avoids leaving the postcode behind.
    items = sorted(
        metadata.items(), key=lambda item: len(item[1] or ""), reverse=True
    )
    for key, value in items:
        token = category_token_for_key(key)
        if token is None or not value:
            continue
        pattern = re.compile(
            r"(?<!\w)" + re.escape(value) + r"(?!\w)", re.IGNORECASE
        )
        text = pattern.sub(token, text)
    return text


def redact_text(text: str, metadata: Optional[dict[str, str]] = None) -> str:
    """Return ``text`` with every recognised personal-data category tokenised."""

    if not text:
        return text

    result = text
    if metadata:
        result = _replace_metadata_values(result, metadata)

    result = _EMAIL_RE.sub(TOKEN_EMAIL, result)
    result = _IBAN_RE.sub(TOKEN_IBAN, result)
    result = _BSN_FORMATTED_RE.sub(TOKEN_BSN, result)
    result = _BSN_RE.sub(TOKEN_BSN, result)
    result = _DOB_LABELLED_RE.sub(
        lambda match: match.group(0).replace(match.group(1), TOKEN_DOB), result
    )
    result = _DOB_NUMERIC_RE.sub(TOKEN_DOB, result)
    result = _POSTCODE_RE.sub(TOKEN_ADDRESS, result)
    return result


def redact_payload(value: Any, metadata: Optional[dict[str, str]] = None) -> Any:
    """Recursively redact every string in a JSON-like payload.

    Used on the complete trace object immediately before serialisation, so that
    redaction is a property of the write path rather than a later cleanup step.
    """

    if isinstance(value, str):
        return redact_text(value, metadata)
    if isinstance(value, dict):
        return {
            key: redact_payload(item, metadata)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_payload(item, metadata) for item in value]
    return value
