"""Validation helpers shared by the data-quality UI and tests."""

EDITABLE_FIELDS = (
    "minutes",
    "goals",
    "assists",
    "total_shots",
    "shots_on_target",
    "key_passes",
    "total_passes",
    "tackles",
)


def parse_non_negative_integer(value):
    """Parse an optional non-negative integer; blank means unknown (NULL)."""
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = int(text)
    except (TypeError, ValueError) as error:
        raise ValueError("Saisis un nombre entier ou laisse le champ vide.") from error
    if parsed < 0:
        raise ValueError("Une statistique ne peut pas être négative.")
    return parsed
