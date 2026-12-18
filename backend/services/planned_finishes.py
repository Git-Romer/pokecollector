"""Match finish-specific requirements before legacy any-finish requirements."""
from collections import defaultdict
from services.collection_csv import normalize_collection_variant


def planned_entry_quantities(entries, owned_items, unavailable_by_item):
    owned = defaultdict(int)
    available = defaultdict(int)
    for item in owned_items:
        key = (item.card_id, normalize_collection_variant(item.variant))
        quantity = max(int(item.quantity or 0), 0)
        owned[key] += quantity
        available[key] += max(quantity - unavailable_by_item.get(item.id, 0), 0)
    result = {}
    for entry in sorted(entries, key=lambda row: row.required_variant is None):
        keys = [key for key in owned if key[0] == entry.card_id
                and (entry.required_variant is None or key[1] == entry.required_variant)]
        counts = []
        for stock in (owned, available):
            remaining = int(entry.required_quantity or 1)
            for key in keys:
                used = min(remaining, stock[key])
                stock[key] -= used
                remaining -= used
            counts.append(int(entry.required_quantity or 1) - remaining)
        result[entry.id] = {'owned_quantity': counts[0], 'available_quantity': counts[1]}
    return result
