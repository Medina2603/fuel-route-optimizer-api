from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(
        max_length=200,
        help_text="'City, ST', 'lat,lon' or a US address. Example: 'Chicago, IL'.",
    )
    finish = serializers.CharField(max_length=200, help_text="Same formats as start.")
    corridor_miles = serializers.FloatField(
        required=False,
        min_value=1,
        max_value=25,
        help_text="Max distance from the route for a station to be used (default 10).",
    )
