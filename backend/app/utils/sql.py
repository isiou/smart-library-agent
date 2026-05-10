"""SQL utility helpers."""


def escape_like(value: str) -> str:
    """Escape SQL LIKE wildcard characters % and _ in user input."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
