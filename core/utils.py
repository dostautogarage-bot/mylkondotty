"""Small shared helpers (coupon formatting, phone and name normalisation)."""
import re
import unicodedata

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


def format_ticket(number):
    """Coupon numbers are always shown with leading zeros: 00001 .. 30000."""
    if number is None:
        return ""
    return str(int(number)).zfill(settings.TICKET_NUMBER_WIDTH)


def format_range(start, end):
    return f"{format_ticket(start)}–{format_ticket(end)}"


def compact_numbers(numbers, fmt=str):
    """``[1, 2, 3, 7, 9, 10]`` -> ``"1–3, 7, 9–10"`` (``fmt`` formats every number)."""
    numbers = sorted(set(int(n) for n in numbers))
    parts, i = [], 0
    while i < len(numbers):
        j = i
        while j + 1 < len(numbers) and numbers[j + 1] == numbers[j] + 1:
            j += 1
        parts.append(fmt(numbers[i]) if i == j else f"{fmt(numbers[i])}–{fmt(numbers[j])}")
        i = j + 1
    return ", ".join(parts)


def format_books(books):
    """Book numbers as a compact list: ``"1–10, 15"``."""
    return compact_numbers(books)


def parse_number_list(raw, *, limit=100000):
    """Parse ``"3, 5-8  12"`` into a sorted list of distinct integers (ranges use ``-`` or ``–``).

    Raises ``ValueError`` for anything that is not a positive number / range, or when the list is
    longer than ``limit`` numbers.
    """
    text = (raw or "").replace("–", "-").replace("—", "-")
    numbers = set()
    for token in re.split(r"[,\s;]+", text.strip()):
        if not token:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", token)
        if not m:
            raise ValueError(token)
        start = int(m.group(1))
        end = int(m.group(2)) if m.group(2) else start
        if start < 1 or end < start or end - start + 1 > limit:
            raise ValueError(token)
        numbers.update(range(start, end + 1))
        if len(numbers) > limit:
            raise ValueError(token)
    return sorted(numbers)


def name_key(value):
    """Case/whitespace/unicode insensitive key used to prevent duplicate names."""
    value = unicodedata.normalize("NFKC", value or "")
    return " ".join(value.split()).casefold()


def clean_text(value):
    """Collapse whitespace and normalise unicode (Malayalam safe) in user text."""
    return " ".join(unicodedata.normalize("NFC", value or "").split())


_PHONE_STRIP = re.compile(r"[\s\-().]")


def normalize_phone(raw):
    """Return the number in ``+<country><number>`` form or raise ValidationError.

    * 10 digit Indian mobile (6-9 first digit), optionally prefixed with 0 / 91 / +91
    * other countries must be entered with a leading ``+`` and 8-15 digits
    """
    value = _PHONE_STRIP.sub("", raw or "")
    invalid = ValidationError(
        _("Enter a valid phone number: a 10 digit Indian mobile number, or +<country code><number>."),
        code="invalid_phone",
    )
    if not value:
        raise invalid
    if value.startswith("00"):
        value = "+" + value[2:]
    if value.startswith("+"):
        digits = value[1:]
        if not digits.isdigit() or not (8 <= len(digits) <= 15) or digits.startswith("0"):
            raise invalid
        if digits.startswith("91") and len(digits) == 12 and digits[2] not in "6789":
            raise invalid
        return "+" + digits
    if not value.isdigit():
        raise invalid
    if len(value) == 11 and value.startswith("0"):
        value = value[1:]
    if len(value) == 12 and value.startswith("91"):
        value = value[2:]
    if len(value) == 10 and value[0] in "6789":
        return "+91" + value
    raise invalid


def whatsapp_digits(phone):
    """Digits-only form of a normalised phone number, as required by wa.me links."""
    return re.sub(r"\D", "", phone or "")


def safe_next(request, default):
    """Return the submitted ``next`` URL if it points back into this site, otherwise ``default``."""
    from django.utils.http import url_has_allowed_host_and_scheme

    target = request.POST.get("next") or request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return default
