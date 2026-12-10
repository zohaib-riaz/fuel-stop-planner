from django.http import JsonResponse

from fueldata.models import Station


def health(request):
    return JsonResponse(
        {"status": "ok", "stations": Station.objects.filter(lat__isnull=False).count()}
    )
