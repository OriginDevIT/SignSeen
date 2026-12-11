"""Middleware for the API."""

from django.http import JsonResponse


class HealthCheckMiddleware:
    """Answer the liveness probe without host validation.

    Platform health checks (load balancers, container probes)
    arrive at the container's internal address, so their Host
    header is an internal IP that no restricted ALLOWED_HOSTS list
    can name in advance. The payload is static and carries no
    data, so answering it ahead of CommonMiddleware's host check -
    and ahead of any HTTPS redirect - is safe, and it is what lets
    production run with an explicit host list at all. Every other
    path keeps full host validation.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/api/health/" and request.method in (
            "GET",
            "HEAD",
        ):
            response = JsonResponse(
                {"status": "ok", "service": "signseen-api"}
            )
            response.headers["X-Frame-Options"] = "DENY"
            return response
        return self.get_response(request)
