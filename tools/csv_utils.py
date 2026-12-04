"""Shared CSV reading utilities."""

import csv

CSV_FIELD_SIZE_LIMIT = 10 * 1024 * 1024


def dict_reader(file, *args, **kwargs):
    """Read CSV files supporting large fields."""

    if csv.field_size_limit() < CSV_FIELD_SIZE_LIMIT:
        csv.field_size_limit(CSV_FIELD_SIZE_LIMIT)

    return csv.DictReader(file, *args, **kwargs)
