import logging
from urllib.parse import urlencode

from django.http import HttpRequest, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services.geocoding import LocationError
from .services.http import ExternalServiceError
from .services.optimizer import NoFeasiblePlanError
from .services.planner import build_fuel_plan
from .services.routing import RouteNotFoundError
from .services.station_index import get_station_index

logger = logging.getLogger(__name__)


def _plan_or_error(data) -> tuple[dict | None, dict | None, int]:
    """Run the planner; return (payload, error, http_status)."""
    serializer = RouteRequestSerializer(data=data)
    if not serializer.is_valid():
        return None, {"error": "Invalid request.", "details": serializer.errors}, 400
    params = serializer.validated_data
    try:
        payload = build_fuel_plan(params["start"], params["finish"], params.get("corridor_miles"))
    except LocationError as exc:
        return None, {"error": str(exc)}, status.HTTP_400_BAD_REQUEST
    except (RouteNotFoundError, NoFeasiblePlanError) as exc:
        return None, {"error": str(exc)}, status.HTTP_422_UNPROCESSABLE_ENTITY
    except ExternalServiceError as exc:
        logger.warning("External service failure: %s", exc)
        return None, {"error": str(exc)}, status.HTTP_502_BAD_GATEWAY
    return payload, None, 200


class RoutePlanView(APIView):
    """Cheapest fuel stops between two US locations.

    GET  /api/v1/route/?start=Chicago, IL&finish=Denver, CO
    POST /api/v1/route/  {"start": "Chicago, IL", "finish": "Denver, CO"}
    """

    def get(self, request: Request) -> Response:
        return self._respond(request, request.query_params)

    def post(self, request: Request) -> Response:
        return self._respond(request, request.data)

    def _respond(self, request: Request, data) -> Response:
        payload, error, code = _plan_or_error(data)
        if error:
            return Response(error, status=code)
        query = urlencode(
            {"start": payload["start"]["query"], "finish": payload["finish"]["query"]}
        )
        payload["map_url"] = request.build_absolute_uri(
            f"{reverse('fuel_routes:route-map')}?{query}"
        )
        # Totals first, the long route geometry last, so the response reads top-down.
        order = [
            "summary",
            "meta",
            "map_url",
            "start",
            "finish",
            "assumptions",
            "fuel_stops",
            "route",
        ]
        return Response({key: payload[key] for key in order})


def route_map_view(request: HttpRequest):
    """Leaflet page that draws the route and the fuel stops (reuses the cached plan)."""
    payload, error, code = _plan_or_error(request.GET)
    return render(
        request,
        "fuel_routes/map.html",
        {
            "plan": payload,
            "error": error,
            "start": request.GET.get("start", ""),
            "finish": request.GET.get("finish", ""),
        },
        status=code,
    )


def health_view(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok", "stations_loaded": len(get_station_index())})
