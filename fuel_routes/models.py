from django.db import models


class FuelStation(models.Model):
    """A truck stop from the assessment's price list, with coordinates resolved offline."""

    class GeocodeSource(models.TextChoices):
        CENSUS_PLACE = "census_place", "US Census Gazetteer (place)"
        CENSUS_COUSUB = "census_cousub", "US Census Gazetteer (county subdivision)"
        NOMINATIM = "nominatim", "OpenStreetMap Nominatim"

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=6, help_text="USD per gallon")
    latitude = models.FloatField()
    longitude = models.FloatField()
    geocode_source = models.CharField(max_length=20, choices=GeocodeSource.choices)

    class Meta:
        ordering = ["opis_id"]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state}) ${self.price}"
