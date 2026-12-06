"""Build `data/fuel_stations_geocoded.csv` and `data/us_places.csv` (run once, offline).

The price list has no coordinates. Calling a geocoder on every API request
would be slow and would break the "few external calls" rule, so coordinates are
resolved here, once, and committed to the repo:

1. Each station's City + State is matched against the US Census Gazetteer
   (places, then county subdivisions). Free, no key, about 97% of stations.
2. The few towns still missing go to OpenStreetMap Nominatim, one request per
   unique town, at the 1 request/second its usage policy asks for.

Truck stop addresses are highway exits ("I-44, EXIT 283"), which street
geocoders do not resolve, so the town centroid is used. It is usually within a
few miles of the exit, which is why the route corridor is a few miles wide.

The same Gazetteer data is also written to `data/us_places.csv`, so the API can
turn "Chicago, IL" into coordinates without any external call.
"""

import csv
import io
import re
import time
import zipfile
from collections import Counter
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from fuel_routes.services.geo import US_STATES, normalize_place_name

GAZETTEER_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/"
    "2024_Gaz_{kind}_national.zip"
)
# Legal suffixes the Gazetteer appends to names ("Tomah city", "Big Cabin town"...).
NAME_SUFFIX = re.compile(
    r"\s+(city and borough|consolidated government|metropolitan government|unified government|"
    r"metro government|urban county|charter township|city|town|village|borough|cdp|municipality|"
    r"township|plantation|comunidad|zona urbana|ccd|ut|gore|grant|purchase|location|"
    r"unorganized territory)$",
    re.IGNORECASE,
)


def clean_gazetteer_name(name: str) -> list[str]:
    """Possible town names for one Gazetteer entry.

    'Nashville-Davidson metropolitan government (balance)' -> ['Nashville-Davidson', 'Nashville']
    """
    base = re.sub(
        r"^(town|city|village) of ", "", name.replace("(balance)", "").strip(), flags=re.I
    )
    for _ in range(2):  # "Boise City city" -> "Boise City" -> "Boise"
        stripped = NAME_SUFFIX.sub("", base, count=1)
        if stripped == base:
            break
        base = stripped
    names = [NAME_SUFFIX.sub("", name.replace("(balance)", "").strip()), base]
    if "-" in base:
        names.append(base.split("-")[0])
    return list(dict.fromkeys(n.strip() for n in names if n.strip()))


class Command(BaseCommand):
    help = "Resolve coordinates for every US station in the price CSV (run once, offline)."

    def add_arguments(self, parser):
        parser.add_argument("--source", default=str(settings.BASE_DIR / "data" / "fuel-prices.csv"))
        parser.add_argument("--cache-dir", default=str(settings.BASE_DIR / "data" / "raw"))
        parser.add_argument(
            "--skip-nominatim", action="store_true", help="Only use the Census Gazetteer."
        )

    def handle(self, *args, **options):
        cache_dir = Path(options["cache_dir"])
        cache_dir.mkdir(parents=True, exist_ok=True)
        conf = settings.FUEL_ROUTE

        places = self.load_gazetteer("place", cache_dir)
        cousubs = self.load_gazetteer("cousubs", cache_dir)
        self.write_places_csv(places, Path(conf["PLACES_CSV"]))

        stations = self.read_price_list(Path(options["source"]))
        resolved, missing = {}, Counter()
        for st in stations:
            key = (normalize_place_name(st["city"]), st["state"])
            if key in places:
                resolved[key] = (*places[key][1:], "census_place")
            elif key in cousubs:
                resolved[key] = (*cousubs[key][1:], "census_cousub")
            else:
                missing[key] += 1
        self.stdout.write(
            f"{len(stations)} US stations, {len(missing)} towns not in the Gazetteer "
            f"({sum(missing.values())} stations)."
        )

        if missing and not options["skip_nominatim"]:
            towns = {(normalize_place_name(s["city"]), s["state"]): s["city"] for s in stations}
            for i, key in enumerate(sorted(missing), 1):
                coords = self.nominatim(towns[key], key[1])
                if coords:
                    resolved[key] = (*coords, "nominatim")
                self.stdout.write(
                    f"  nominatim {i}/{len(missing)} {towns[key]}, {key[1]}: {coords}"
                )
                time.sleep(1.1)

        out_path = Path(conf["STATIONS_CSV"])
        written, dropped = 0, []
        with out_path.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(
                [
                    "opis_id",
                    "name",
                    "address",
                    "city",
                    "state",
                    "rack_id",
                    "price",
                    "latitude",
                    "longitude",
                    "geocode_source",
                ]
            )
            for st in stations:
                key = (normalize_place_name(st["city"]), st["state"])
                if key not in resolved:
                    dropped.append(f"{st['city']}, {st['state']}")
                    continue
                lat, lon, source = resolved[key]
                writer.writerow(
                    [
                        st["opis_id"],
                        st["name"],
                        st["address"],
                        st["city"],
                        st["state"],
                        st["rack_id"],
                        st["price"],
                        f"{lat:.6f}",
                        f"{lon:.6f}",
                        source,
                    ]
                )
                written += 1
        self.stdout.write(self.style.SUCCESS(f"Wrote {written} stations to {out_path}"))
        if dropped:
            self.stdout.write(self.style.WARNING(f"Dropped {len(dropped)} unresolved: {dropped}"))

    # --- helpers -------------------------------------------------------------

    def read_price_list(self, path: Path) -> list[dict]:
        """US stations only, one row per OPIS ID.

        Some IDs appear several times with different prices (different rack
        IDs / name variants of the same stop). The lowest price is kept: it is
        the best price a driver can get at that stop.
        """
        best: dict[int, dict] = {}
        skipped_non_us = 0
        with path.open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                state = row["State"].strip().upper()
                if state not in US_STATES:  # Canadian provinces are in the file too
                    skipped_non_us += 1
                    continue
                station = {
                    "opis_id": int(row["OPIS Truckstop ID"]),
                    "name": row["Truckstop Name"].strip(),
                    "address": row["Address"].strip(),
                    "city": row["City"].strip(),
                    "state": state,
                    "rack_id": row["Rack ID"].strip(),
                    "price": float(row["Retail Price"]),
                }
                current = best.get(station["opis_id"])
                if current is None or station["price"] < current["price"]:
                    best[station["opis_id"]] = station
        self.stdout.write(f"Skipped {skipped_non_us} rows outside the USA.")
        return sorted(best.values(), key=lambda s: s["opis_id"])

    def load_gazetteer(self, kind: str, cache_dir: Path) -> dict:
        path = cache_dir / f"2024_Gaz_{kind}_national.zip"
        if not path.exists():
            self.stdout.write(f"Downloading Census Gazetteer ({kind})...")
            resp = requests.get(GAZETTEER_URL.format(kind=kind), timeout=60)
            resp.raise_for_status()
            path.write_bytes(resp.content)
        index: dict[tuple[str, str], tuple[str, float, float]] = {}
        with zipfile.ZipFile(path) as zf:
            name = next(n for n in zf.namelist() if n.endswith(".txt"))
            text = io.TextIOWrapper(zf.open(name), encoding="latin-1")
            for row in csv.DictReader(text, delimiter="\t"):
                row = {k.strip(): (v or "").strip() for k, v in row.items()}
                if row["USPS"] not in US_STATES:
                    continue
                lat, lon = float(row["INTPTLAT"]), float(row["INTPTLONG"])
                for town in clean_gazetteer_name(row["NAME"]):
                    index.setdefault((normalize_place_name(town), row["USPS"]), (town, lat, lon))
        return index

    def write_places_csv(self, places: dict, path: Path) -> None:
        with path.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["key", "name", "state", "latitude", "longitude"])
            for (key, state), (town, lat, lon) in sorted(places.items()):
                writer.writerow([key, town, state, f"{lat:.5f}", f"{lon:.5f}"])
        self.stdout.write(f"Wrote {len(places)} places to {path}")

    def nominatim(self, city: str, state: str):
        conf = settings.FUEL_ROUTE
        try:
            resp = requests.get(
                f"{conf['NOMINATIM_BASE_URL']}/search",
                params={
                    "city": city,
                    "state": state,
                    "countrycodes": "us",
                    "format": "jsonv2",
                    "limit": 1,
                },
                headers={"User-Agent": conf["HTTP_USER_AGENT"]},
                timeout=conf["HTTP_TIMEOUT_SECONDS"],
            )
            resp.raise_for_status()
            data = resp.json()
        except requests.RequestException as exc:
            self.stdout.write(self.style.WARNING(f"  nominatim error for {city}, {state}: {exc}"))
            return None
        if not data:
            return None
        return float(data[0]["lat"]), float(data[0]["lon"])
