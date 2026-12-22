"""Propose taxi zone classifications from 2025 fee shares, lookup CSV, and shapefile."""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from pathlib import Path
import sys
import zipfile

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize
from matplotlib.patches import Polygon
from matplotlib.collections import PatchCollection
import matplotlib.patheffects as patheffects
import shapefile

ZIP_PATH = Path("data/reference/taxi_zones.zip")
SHP_DIR = Path("data/reference/taxi_zones")
SHP_PATH = SHP_DIR / "taxi_zones.shp"
LOOKUP_PATH = Path("data/reference/taxi_zone_lookup.csv")
OUT_CSV = Path("docs/zone_classification.csv")
OUT_MAP = Path("docs/zone_map_manhattan.png")

SERVICES = {
    "yellow": ("data/raw/yellow_tripdata_2025-*.parquet", "tpep_pickup_datetime"),
    "green": ("data/raw/green_tripdata_2025-*.parquet", "lpep_pickup_datetime"),
    "fhvhv": ("data/raw/fhvhv_tripdata_2025-*.parquet", "pickup_datetime"),
}

POST_START = "2025-01-05 00:00:00"
POST_END = "2026-01-01 00:00:00"
OUTER_BOROUGHS = {"Brooklyn", "Queens", "Bronx", "Staten Island"}


def extract_shapefile() -> None:
    """Extract taxi_zones.zip files directly into data/reference/taxi_zones/."""
    if not ZIP_PATH.exists():
        print(f"ERROR: Missing shapefile archive: {ZIP_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)
    SHP_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ZIP_PATH, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = SHP_DIR / Path(info.filename).name
            with zf.open(info) as src, target.open("wb") as dst:
                dst.write(src.read())


def load_lookup_and_shapefile() -> tuple[list[dict[str, str]], shapefile.Reader, dict[str, object]]:
    """Load lookup CSV and shapefile, auditing LocationID mismatches and duplicates."""
    if not LOOKUP_PATH.exists():
        print(f"ERROR: Missing lookup CSV: {LOOKUP_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)
    if not SHP_PATH.exists():
        print(f"ERROR: Missing shapefile: {SHP_PATH.as_posix()}", file=sys.stderr)
        sys.exit(1)

    with LOOKUP_PATH.open("r", newline="", encoding="utf-8") as fh:
        csv_rows = list(csv.DictReader(fh))

    sf = shapefile.Reader(str(SHP_PATH))
    shp_records = [rec.as_dict() for rec in sf.records()]

    csv_ids = [int(r["LocationID"]) for r in csv_rows]
    shp_ids = [int(r["LocationID"]) for r in shp_records]

    csv_dups = {k: v for k, v in Counter(csv_ids).items() if v > 1}
    shp_dups = {k: v for k, v in Counter(shp_ids).items() if v > 1}
    in_csv_not_shp = sorted(set(csv_ids) - set(shp_ids))
    in_shp_not_csv = sorted(set(shp_ids) - set(csv_ids))

    csv_by_id = {int(r["LocationID"]): r for r in csv_rows}
    attr_diffs: list[dict[str, object]] = []
    for rec in shp_records:
        lid = int(rec["LocationID"])
        if lid in csv_by_id:
            csv_rec = csv_by_id[lid]
            if csv_rec["Borough"] != rec.get("borough") or csv_rec["Zone"] != rec.get("zone"):
                attr_diffs.append(
                    {
                        "LocationID": lid,
                        "csv": (csv_rec["Borough"], csv_rec["Zone"]),
                        "shp": (rec.get("borough"), rec.get("zone")),
                    }
                )

    audit = {
        "csv_count": len(csv_rows),
        "shp_count": len(shp_records),
        "csv_dups": csv_dups,
        "shp_dups": shp_dups,
        "in_csv_not_shp": in_csv_not_shp,
        "in_shp_not_csv": in_shp_not_csv,
        "attr_diffs": attr_diffs,
        "csv_by_id": csv_by_id,
    }
    return csv_rows, sf, audit


def print_mismatch_report(audit: dict[str, object]) -> None:
    """Print full LocationID mismatch and duplicate audit report."""
    print("=== LOOKUP CSV vs SHAPEFILE MISMATCH REPORT ===")
    print(f"Lookup CSV rows: {audit['csv_count']}")
    print(f"Shapefile records: {audit['shp_count']}")
    print(f"Duplicate LocationIDs in CSV: {audit['csv_dups'] or 'None'}")
    print(f"Duplicate LocationIDs in Shapefile: {audit['shp_dups'] or 'None'}")

    in_csv_not_shp = audit["in_csv_not_shp"]
    csv_by_id = audit["csv_by_id"]
    if in_csv_not_shp:
        details = [
            f"{lid} ({csv_by_id[lid]['Borough']} / {csv_by_id[lid]['Zone']})"
            for lid in in_csv_not_shp
        ]
        print(f"In Lookup CSV but missing from Shapefile ({len(in_csv_not_shp)}): {', '.join(details)}")
    else:
        print("In Lookup CSV but missing from Shapefile: None")

    in_shp_not_csv = audit["in_shp_not_csv"]
    print(f"In Shapefile but missing from Lookup CSV: {in_shp_not_csv or 'None'}")

    attr_diffs = audit["attr_diffs"]
    print(f"Borough/Zone attribute mismatches: {attr_diffs or 'None'}")


def compute_fee_shares() -> tuple[dict[str, dict[str, dict[int, tuple[int, float]]]], dict[str, dict[str, int]]]:
    """Query DuckDB for post-policy (2025-01-05..2025-12-31) trips, fee shares, and null fee counts."""
    con = duckdb.connect()
    stats: dict[str, dict[str, dict[int, tuple[int, float]]]] = {}
    null_counts: dict[str, dict[str, int]] = {}

    for service, (glob_path, pickup_col) in SERVICES.items():
        where_clause = (
            f"{pickup_col} >= TIMESTAMP '{POST_START}' "
            f"AND {pickup_col} < TIMESTAMP '{POST_END}'"
        )
        total_trips, null_fees = con.execute(
            f"""
            SELECT
                COUNT(*) AS total_trips,
                COUNT(*) FILTER (WHERE cbd_congestion_fee IS NULL) AS null_fees
            FROM read_parquet('{glob_path}')
            WHERE {where_clause}
            """
        ).fetchone()
        null_counts[service] = {
            "total_trips": int(total_trips),
            "null_fee_rows": int(null_fees),
        }

        service_stats: dict[str, dict[int, tuple[int, float]]] = {}
        for side, col in (("pu", "PULocationID"), ("do", "DOLocationID")):
            rows = con.execute(
                f"""
                SELECT
                    {col} AS location_id,
                    COUNT(*) AS trips,
                    COALESCE(AVG(CASE WHEN cbd_congestion_fee > 0 THEN 1.0 ELSE 0.0 END), 0.0) AS fee_share
                FROM read_parquet('{glob_path}')
                WHERE {where_clause}
                GROUP BY {col}
                """
            ).fetchall()
            service_stats[side] = {
                int(lid): (int(trips), float(share))
                for lid, trips, share in rows
                if lid is not None
            }
        stats[service] = service_stats

    return stats, null_counts


def propose_group(
    row: dict[str, str],
    stats: dict[str, dict[str, dict[int, tuple[int, float]]]],
    mismatch_ids: set[int],
) -> tuple[str, str]:
    """Propose zone group strictly from lookup attributes, shapefile audit, and empirical shares."""
    lid = int(row["LocationID"])
    borough = row["Borough"]
    service_zone = row["service_zone"]

    f_pu_n, f_pu_s = stats["fhvhv"]["pu"].get(lid, (0, 0.0))
    f_do_n, f_do_s = stats["fhvhv"]["do"].get(lid, (0, 0.0))
    y_pu_n, y_pu_s = stats["yellow"]["pu"].get(lid, (0, 0.0))
    y_do_n, y_do_s = stats["yellow"]["do"].get(lid, (0, 0.0))
    g_pu_n, g_pu_s = stats["green"]["pu"].get(lid, (0, 0.0))

    if borough in {"Unknown", "N/A"} or service_zone == "N/A":
        note = "not in shapefile" if lid in mismatch_ids else "lookup N/A"
        return "unknown", f"Non-NYC/unknown lookup entry ({note}; Borough={borough}, service_zone={service_zone})."

    if service_zone in {"Airports", "EWR"}:
        return (
            "airport",
            f"Airport service_zone={service_zone} in lookup; "
            f"fhvhv_pu_share={f_pu_s:.4f} ({f_pu_n:,}), yellow_pu_share={y_pu_s:.4f} ({y_pu_n:,}).",
        )

    if borough in OUTER_BOROUGHS:
        if f_pu_s >= 0.50 or y_pu_s >= 0.60:
            return (
                "boundary",
                f"Outer borough ({borough}) but high fee share requires review: "
                f"fhvhv_pu_share={f_pu_s:.4f}, yellow_pu_share={y_pu_s:.4f}.",
            )
        return (
            "control",
            f"Outer borough ({borough}, service_zone={service_zone}); "
            f"fhvhv_pu_share={f_pu_s:.4f} ({f_pu_n:,}), yellow_pu_share={y_pu_s:.4f} ({y_pu_n:,}).",
        )

    if borough == "Manhattan":
        if lid in mismatch_ids:
            return "boundary", "Manhattan zone has lookup/shapefile mismatch; marked boundary for review."

        if f_pu_n < 100 and y_pu_n < 100:
            return (
                "boundary",
                f"Tiny/zero Manhattan pickup sample (fhvhv_pu={f_pu_n}, yellow_pu={y_pu_n}, "
                f"fhvhv_do={f_do_n} at share={f_do_s:.4f}); island/unclear status.",
            )

        if f_pu_s >= 0.90 and f_do_s >= 0.90 and y_pu_s >= 0.90 and y_do_s >= 0.90:
            return (
                "treated",
                f"Consistent >90% post-policy fee share across HVFHV and Yellow PU/DO "
                f"(fhvhv_pu={f_pu_s:.4f}, fhvhv_do={f_do_s:.4f}, yellow_pu={y_pu_s:.4f}, yellow_do={y_do_s:.4f}).",
            )

        if f_pu_s >= 0.50 or y_pu_s >= 0.50:
            return (
                "boundary",
                f"Intermediate Manhattan fee share (50%-90% band; straddles or borders 60th St): "
                f"fhvhv_pu={f_pu_s:.4f}, fhvhv_do={f_do_s:.4f}, yellow_pu={y_pu_s:.4f}, green_pu={g_pu_s:.4f}.",
            )

        return (
            "spillover",
            f"Manhattan zone outside treated/boundary core (fhvhv_pu_share={f_pu_s:.4f} < 0.50, "
            f"yellow_pu_share={y_pu_s:.4f}, green_pu_share={g_pu_s:.4f}).",
        )

    return "boundary", f"Unhandled borough '{borough}' marked boundary for review."


def write_classification_csv(
    csv_rows: list[dict[str, str]],
    stats: dict[str, dict[str, dict[int, tuple[int, float]]]],
    audit: dict[str, object],
) -> list[dict[str, object]]:
    """Write docs/zone_classification.csv and return rows for summary reporting."""
    mismatch_ids = set(audit["in_csv_not_shp"]) | set(audit["in_shp_not_csv"]) | {
        d["LocationID"] for d in audit["attr_diffs"]
    }

    fieldnames = [
        "LocationID",
        "borough",
        "zone",
        "yellow_pu_trips",
        "yellow_pu_fee_share",
        "yellow_do_trips",
        "yellow_do_fee_share",
        "green_pu_trips",
        "green_pu_fee_share",
        "green_do_trips",
        "green_do_fee_share",
        "fhvhv_pu_trips",
        "fhvhv_pu_fee_share",
        "fhvhv_do_trips",
        "fhvhv_do_fee_share",
        "proposed_group",
        "reason",
        "approved",
    ]

    output_rows: list[dict[str, object]] = []
    for row in sorted(csv_rows, key=lambda r: int(r["LocationID"])):
        lid = int(row["LocationID"])
        group, reason = propose_group(row, stats, mismatch_ids)
        rec: dict[str, object] = {
            "LocationID": lid,
            "borough": row["Borough"],
            "zone": row["Zone"],
        }
        for svc in ("yellow", "green", "fhvhv"):
            for side in ("pu", "do"):
                trips, share = stats[svc][side].get(lid, (0, 0.0))
                rec[f"{svc}_{side}_trips"] = trips
                rec[f"{svc}_{side}_fee_share"] = f"{share:.6f}"
        rec["proposed_group"] = group
        rec["reason"] = reason
        rec["approved"] = ""
        output_rows.append(rec)

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    return output_rows


def ring_area_and_centroid(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Compute signed area and centroid of a closed polygon ring."""
    if len(pts) < 3:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return 0.0, sum(xs) / max(len(xs), 1), sum(ys) / max(len(ys), 1)
    area2 = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        cross = x0 * y1 - x1 * y0
        area2 += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area2) < 1e-12:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return 0.0, sum(xs) / len(xs), sum(ys) / len(ys)
    return abs(area2) / 2.0, cx / (3.0 * area2), cy / (3.0 * area2)


def plot_manhattan_map(
    sf: shapefile.Reader, stats: dict[str, dict[str, dict[int, tuple[int, float]]]]
) -> None:
    """Plot Manhattan zones shaded by HVFHV pickup fee share and labelled by LocationID."""
    fig, ax = plt.subplots(figsize=(11, 17), dpi=220)
    cmap = plt.get_cmap("YlOrRd")
    norm = Normalize(vmin=0.0, vmax=1.0)

    patches: list[Polygon] = []
    face_colors: list[tuple[float, float, float, float]] = []
    zero_trip_patches: list[Polygon] = []
    labels: list[tuple[float, float, int, float]] = []

    all_x: list[float] = []
    all_y: list[float] = []

    for shape_rec in sf.iterShapeRecords():
        rec = shape_rec.record.as_dict()
        if rec.get("borough") != "Manhattan":
            continue
        lid = int(rec["LocationID"])
        pu_trips, pu_share = stats["fhvhv"]["pu"].get(lid, (0, 0.0))

        points = shape_rec.shape.points
        parts = list(shape_rec.shape.parts) + [len(points)]
        best_area = -1.0
        best_centroid = (0.0, 0.0)

        for p_idx in range(len(parts) - 1):
            ring = points[parts[p_idx] : parts[p_idx + 1]]
            poly = Polygon(ring, closed=True)
            if pu_trips == 0:
                zero_trip_patches.append(poly)
            else:
                patches.append(poly)
                face_colors.append(cmap(norm(pu_share)))

            all_x.extend(pt[0] for pt in ring)
            all_y.extend(pt[1] for pt in ring)
            area, cx, cy = ring_area_and_centroid(ring)
            if area > best_area:
                best_area = area
                best_centroid = (cx, cy)

        labels.append((best_centroid[0], best_centroid[1], lid, pu_share))

    if patches:
        pc = PatchCollection(patches, facecolors=face_colors, edgecolors="#333333", linewidths=0.55)
        ax.add_collection(pc)
    if zero_trip_patches:
        zpc = PatchCollection(
            zero_trip_patches,
            facecolors="#d9d9d9",
            edgecolors="#333333",
            linewidths=0.55,
            hatch="///",
        )
        ax.add_collection(zpc)

    for cx, cy, lid, pu_share in labels:
        text_color = "white" if pu_share >= 0.75 else "#111111"
        stroke_color = "#111111" if pu_share >= 0.75 else "white"
        txt = ax.text(
            cx,
            cy,
            str(lid),
            ha="center",
            va="center",
            fontsize=6.2,
            fontweight="bold",
            color=text_color,
            zorder=5,
        )
        txt.set_path_effects([patheffects.withStroke(linewidth=1.3, foreground=stroke_color)])

    pad_x = (max(all_x) - min(all_x)) * 0.04
    pad_y = (max(all_y) - min(all_y)) * 0.02
    ax.set_xlim(min(all_x) - pad_x, max(all_x) + pad_x)
    ax.set_ylim(min(all_y) - pad_y, max(all_y) + pad_y)
    ax.set_aspect("equal")
    ax.axis("off")

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, fraction=0.032, pad=0.02)
    cbar.set_label("HVFHV Pickup Share with cbd_congestion_fee > 0 (2025-01-05 to 2025-12-31)", fontsize=10)

    ax.set_title(
        "Manhattan Taxi Zones by HVFHV Pickup Fee Share\n(Grey hatched = 0 HVFHV pickups in period)",
        fontsize=12,
        fontweight="bold",
        pad=12,
    )
    OUT_MAP.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT_MAP, bbox_inches="tight")
    plt.close(fig)


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Propose taxi zone classifications from 2025 fee shares and shapefile."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite docs/zone_classification.csv even if the approved column is already populated.",
    )
    return parser.parse_args()


def has_approved_values() -> bool:
    """Return True if docs/zone_classification.csv exists with any non-empty approved value."""
    if not OUT_CSV.exists():
        return False
    with OUT_CSV.open("r", newline="", encoding="utf-8") as fh:
        return any((row.get("approved") or "").strip() != "" for row in csv.DictReader(fh))


def main() -> None:
    """Run shapefile extraction, audit, DuckDB fee share aggregation, CSV output, and map plot."""
    args = parse_args()
    if has_approved_values() and not args.force:
        print(
            f"ERROR: {OUT_CSV.as_posix()} already has populated 'approved' values. "
            "Refusing to overwrite; pass --force to regenerate.",
            file=sys.stderr,
        )
        sys.exit(1)

    extract_shapefile()
    csv_rows, sf, audit = load_lookup_and_shapefile()
    print_mismatch_report(audit)

    stats, null_counts = compute_fee_shares()
    print("\n=== NULL cbd_congestion_fee COUNTS (2025-01-05 to 2025-12-31) ===")
    for svc, info in null_counts.items():
        print(f"{svc}: total_trips={info['total_trips']:,}, null_fee_rows={info['null_fee_rows']:,}")

    output_rows = write_classification_csv(csv_rows, stats, audit)
    plot_manhattan_map(sf, stats)

    group_counts = Counter(str(r["proposed_group"]) for r in output_rows)
    print("\n=== PROPOSED GROUP COUNTS ===")
    for grp, cnt in sorted(group_counts.items()):
        print(f"{grp}: {cnt}")

    print("\n=== MANHATTAN ZONES SORTED BY HVFHV PICKUP FEE SHARE ===")
    mht_rows = [r for r in output_rows if r["borough"] == "Manhattan"]
    mht_rows.sort(key=lambda r: float(str(r["fhvhv_pu_fee_share"])), reverse=True)
    for r in mht_rows:
        print(
            f"{int(r['LocationID']):3d} | {str(r['zone']):45s} | "
            f"fhvhv_pu={r['fhvhv_pu_fee_share']} ({int(r['fhvhv_pu_trips']):9,}) | "
            f"fhvhv_do={r['fhvhv_do_fee_share']} | "
            f"yel_pu={r['yellow_pu_fee_share']} ({int(r['yellow_pu_trips']):8,}) | "
            f"grn_pu={r['green_pu_fee_share']} ({int(r['green_pu_trips']):6,}) | "
            f"{r['proposed_group']}"
        )

    print(f"\nWrote {OUT_CSV.as_posix()} ({len(output_rows)} rows) and {OUT_MAP.as_posix()}")


if __name__ == "__main__":
    main()
