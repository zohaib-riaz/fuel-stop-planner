"""Turns every known failure into a clean JSON error with the right status code."""

import logging
import math

from django.core.exceptions import RequestDataTooBig
from rest_framework import exceptions, status
from rest_framework.response import Response

from fueldata.places import LocationError
from planner.optimizer import InfeasibleRoute
from planner.routing import NoRouteError, RoutingUnavailable


class SameLocation(Exception):
    """Raised when origin and destination are the same place."""


class NoStationData(Exception):
    """Raised when no fuel prices are loaded on the server."""


ERRORS = [
    (LocationError, status.HTTP_400_BAD_REQUEST, None),
    (SameLocation, status.HTTP_400_BAD_REQUEST, "same_location"),
    (NoRouteError, status.HTTP_422_UNPROCESSABLE_ENTITY, "no_route"),
    (InfeasibleRoute, status.HTTP_422_UNPROCESSABLE_ENTITY, "no_fuel_coverage"),
    (RoutingUnavailable, status.HTTP_502_BAD_GATEWAY, "routing_unavailable"),
    (NoStationData, status.HTTP_503_SERVICE_UNAVAILABLE, "no_station_data"),
]


def error_body(code, message):
    """The one error shape the API uses."""
    return {"error": {"code": code, "message": message}}


def describe(exc):
    """(status, body) for a known exception, or None."""
    if isinstance(exc, RequestDataTooBig):
        return status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, error_body(
            "too_large", "Request body too large."
        )
    if isinstance(exc, RecursionError):
        return status.HTTP_400_BAD_REQUEST, error_body("parse_error", "JSON is nested too deeply.")
    for cls, http_status, code in ERRORS:
        if isinstance(exc, cls):
            return http_status, error_body(code or exc.code, str(exc))
    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail
        if isinstance(detail, dict):
            message = "; ".join(f"{k}: {' '.join(map(str, v))}" for k, v in detail.items())
        else:
            message = " ".join(map(str, detail))
        return status.HTTP_400_BAD_REQUEST, error_body("invalid_input", message)
    if isinstance(exc, exceptions.APIException):
        code = "not_found" if isinstance(exc, exceptions.NotFound) else exc.default_code
        return exc.status_code, error_body(code, str(exc.detail))
    return None


log = logging.getLogger(__name__)


def handler(exc, context):
    """DRF exception handler: known errors get their code, anything else is logged as a 500."""
    found = describe(exc)
    if found is None:
        log.exception("Unhandled error", exc_info=exc)
        found = 500, error_body("internal_error", "Something went wrong on our side.")
    response = Response(found[1], status=found[0])
    if isinstance(exc, exceptions.Throttled) and exc.wait:
        response["Retry-After"] = str(math.ceil(exc.wait))
    return response
