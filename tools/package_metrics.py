from pathlib import Path

import csv
from tools.csv_utils import dict_reader
import math


def load_package_metrics(
    designite_dir: Path,
    target_name: str,
) -> dict:

    path = Path(designite_dir) / "TypeMetrics.csv"

    if not path.is_file():
        return {
            "found": False,
            "source": path.name,
            "reason": "metrics_file_unavailable",
            "row": {},
            "numeric": {},
        }

    with path.open(
        encoding="utf-8-sig",
        newline="",
    ) as f:

        rows = [
            row for row in dict_reader(f)
            if row["Package"].strip() == target_name
        ]

    if not rows:
        return {
            "found": False,
            "source": path.name,
            "reason": "target_not_found",
            "row": {},
            "numeric": {},
        }

    unique_types = {
        row["Class"] for row in rows
    }

    numeric = {
        "TypeCount": len(rows),
        "UniqueTypeCount": len(unique_types),
    }

    def values_for(metric):

        values = []

        for row in rows:

            try:
                value = float(row[metric])
            except (ValueError, TypeError, KeyError):
                continue

            if math.isfinite(value) and value >= 0:
                values.append(value)

        return values

    for metric in ["LOC", "NOM", "NOF", "WMC"]:

        values = values_for(metric)

        if len(values) == len(rows):
            numeric[f"Sum_{metric}"] = sum(values)

    for metric in ["WMC", "LCOM", "Fan-In", "Fan-Out"]:

        values = values_for(metric)

        if values:
            numeric[f"Mean_{metric}"] = (
                sum(values) / len(values)
            )
            numeric[f"ValidCount_{metric}"] = len(values)

    return {
        "found": True,
        "source": path.name,
        "aggregation": "package_type_records",
        "matches": len(rows),
        "row": {
            "Package": target_name,
            "TypeRecords": len(rows),
            "UniqueTypeNames": len(unique_types),
        },
        "numeric": numeric,
        "unavailable_metrics": [
            "Ca",
            "Ce",
            "Instability",
        ],
    }
