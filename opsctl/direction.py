"""The art-direction question: only the owner picks (the hub refuses a device's answer too, contract v3.96)."""

OWNER_ONLY = ("ART DIRECTION (", "HELPMEE (art direction")


def reserved(text):
    """Whether text is an art-direction question, or the HELPMEE of one whose images failed."""
    return str(text or "").startswith(OWNER_ONLY)
