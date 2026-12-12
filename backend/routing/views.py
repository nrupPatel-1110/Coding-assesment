import logging

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import AnalyzeRequestSerializer, HeatmapRequestSerializer
from .services import providers as provider_module
from .services.errors import ServiceError
from .services.heatmap import build_heatmap
from .services.planner import plan_trip

logger = logging.getLogger(__name__)


def error_response(message: str, code: int, details: dict | None = None) -> Response:
    body: dict = {"error": message}
    if details:
        body["details"] = details
    return Response(body, status=code)


def validation_response(errors: dict) -> Response:
    # DRF gives {field: [messages]}; the UI wants one string per field.
    flat = {field: " ".join(str(m) for m in (msgs if isinstance(msgs, list) else [msgs])) for field, msgs in errors.items()}
    return error_response("Please fix the highlighted fields.", status.HTTP_400_BAD_REQUEST, flat)


class HealthView(APIView):
    throttle_classes: list = []

    def get(self, request):
        return Response({"status": "ok"})


class GeocodeView(APIView):
    """GET /api/geocode?q=chicago, suggestions for the typeahead."""

    throttle_scope = "geocode"

    def get(self, request):
        query = request.query_params.get("q", "")
        try:
            places = provider_module.get_providers().geocoder.search(query, limit=5)
        except ServiceError as exc:
            return error_response(exc.message, exc.status_code)
        return Response({"results": [p.to_dict() for p in places]})


class AnalyzeView(APIView):
    """POST /api/analyze: three routes, weather at each ETA, risk, and a recommendation."""

    throttle_scope = "plan"

    def post(self, request):
        serializer = AnalyzeRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return validation_response(serializer.errors)
        try:
            plan = plan_trip(serializer.to_trip_request(), provider_module.get_providers())
        except ServiceError as exc:
            return error_response(exc.message, exc.status_code)
        except Exception:  # noqa: BLE001 - the client should always get JSON back
            logger.exception("Unhandled error while planning trip")
            return error_response("Something went wrong while planning this trip.", status.HTTP_500_INTERNAL_SERVER_ERROR)
        return Response(plan)


class HeatmapView(APIView):
    """POST /api/heatmap: hourly risk for 48 hours at points along the trip corridor."""

    throttle_scope = "plan"

    def post(self, request):
        serializer = HeatmapRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return validation_response(serializer.errors)
        data = serializer.validated_data
        try:
            result = build_heatmap(data["points"], data["start"], data["load_weight_lb"], provider_module.get_providers().weather)
        except ServiceError as exc:
            return error_response(exc.message, exc.status_code)
        except Exception:  # noqa: BLE001
            logger.exception("Unhandled error while building heatmap")
            return error_response("Something went wrong while loading the forecast.", status.HTTP_500_INTERNAL_SERVER_ERROR)
        return Response(result)
