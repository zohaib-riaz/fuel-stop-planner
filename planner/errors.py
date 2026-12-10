from rest_framework import exceptions, status
from rest_framework.response import Response

from fueldata.places import LocationError
from planner.optimizer import InfeasibleRoute
from planner.routing import NoRouteError, RoutingUnavailable


class SameLocation(Exception):
    pass


ERRORS = [
    (LocationError, status.HTTP_400_BAD_REQUEST, None),
    (SameLocation, status.HTTP_400_BAD_REQUEST, "same_location"),
    (NoRouteError, status.HTTP_422_UNPROCESSABLE_ENTITY, "no_route"),
    (InfeasibleRoute, status.HTTP_422_UNPROCESSABLE_ENTITY, "no_fuel_coverage"),
    (RoutingUnavailable, status.HTTP_502_BAD_GATEWAY, "routing_unavailable"),
]


def error_body(code, message):
    return {"error": {"code": code, "message": message}}


def describe(exc):
    """(status, body) for a known exception, or None."""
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


def handler(exc, context):
    found = describe(exc)
    return Response(found[1], status=found[0]) if found else None
