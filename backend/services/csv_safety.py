"""Neutralise spreadsheet formula injection when writing CSV exports.

Excel and LibreOffice evaluate a cell as a formula when its text begins with
``=``, ``+``, ``-``, ``@``, a tab or a carriage return. Card, set and
printing-detail names can originate from another user's custom-card template,
so a value one user chooses can reach another user's exported CSV. Prefixing
such a cell with an apostrophe keeps it as literal text in the spreadsheet,
which is the conventional marker; numeric cells are returned unchanged so
prices (including negative ones) still export as numbers.
"""

# Characters that make a spreadsheet treat the cell as a formula. Tab and line
# breaks are included because some spreadsheet versions trim them before
# deciding, and a leading newline can still smuggle the formula through.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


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
    candidate = text.lstrip(" \t\r\n")
    if text.startswith(FORMULA_PREFIXES) or candidate.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text
