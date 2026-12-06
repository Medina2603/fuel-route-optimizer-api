"""Load data/fuel_stations_geocoded.csv into the database (idempotent)."""

import csv
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from fuel_routes.models import FuelStation
from fuel_routes.services.station_index import reset_station_index


class Command(BaseCommand):
    help = "Load the geocoded fuel stations CSV into the database (replaces existing rows)."

    def add_arguments(self, parser):
        parser.add_argument("--path", default=str(settings.FUEL_ROUTE["STATIONS_CSV"]))

    def handle(self, *args, **options):
        path = Path(options["path"])
        with path.open(newline="") as fh:
            stations = [
                FuelStation(
                    opis_id=int(row["opis_id"]),
                    name=row["name"],
                    address=row["address"],
                    city=row["city"],
                    state=row["state"],
                    rack_id=int(row["rack_id"]) if row["rack_id"] else None,
                    price=Decimal(row["price"]),
                    latitude=float(row["latitude"]),
                    longitude=float(row["longitude"]),
                    geocode_source=row["geocode_source"],
                )
                for row in csv.DictReader(fh)
            ]
        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)
        reset_station_index()
        self.stdout.write(self.style.SUCCESS(f"Loaded {len(stations)} fuel stations from {path}"))
