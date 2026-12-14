"""Neutralise spreadsheet formula injection when writing CSV exports.

Excel and LibreOffice evaluate a cell as a formula when its text begins with
``=``, ``+``, ``-``, ``@``, a tab or a carriage return. Card, set and
printing-detail names can originate from another user's custom-card template,
so a value one user chooses can reach another user's exported CSV. Prefixing
such a cell with an apostrophe uses the conventional literal-text marker;
numeric cells remain numeric, including negative prices. Spreadsheet import
settings differ, and saving/reopening in Excel can remove this protection.
This is not a universal spreadsheet-execution guarantee.
"""

# Characters that make a spreadsheet treat the cell as a formula. Tab and line
# breaks are included because some spreadsheet versions trim them before
# deciding, and a leading newline can still smuggle the formula through.
SIGN_PREFIXES = ("=", "+", "-", "@", "＝", "＋", "－", "＠")
FORMULA_PREFIXES = SIGN_PREFIXES + ("\t", "\r", "\n")


def _looks_like_formula(text: str) -> bool:
    return text.startswith(FORMULA_PREFIXES) or text.lstrip(" \t\r\n").startswith(
        SIGN_PREFIXES
    )


def csv_safe_cell(value):
    """Return ``value`` as CSV text with formula-triggering cells neutralised.

    Numeric values and ``None``/empty strings pass through untouched (``None``
    becomes an empty cell). Other values are inspected both as-is and with
    leading whitespace removed, because spreadsheets differ on whether they
    trim whitespace before interpreting the cell.
    """

    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    # Escape an existing apostrophe run too, so importing removes only the
    # guard added here, never a literal apostrophe from the original value.
    if _looks_like_formula(text.lstrip("'")):
        return "'" + text
    return text


def csv_unguard_cell(value):
    """Undo :func:`csv_safe_cell` when a guarded cell is imported again.

    Removes exactly one leading guard, preserving any original apostrophes.
    Decode app-exported cells before whitespace normalization. For externally
    authored CSV, a guard is indistinguishable from a literal apostrophe;
    this decoder follows the application's export convention.
    """

    if value is None:
        return None
    text = str(value)
    if text.startswith("'") and _looks_like_formula(text.lstrip("'")):
        return text[1:]
    return text
