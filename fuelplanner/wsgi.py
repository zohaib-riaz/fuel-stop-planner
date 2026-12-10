import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fuelplanner.settings")

application = get_wsgi_application()

if os.environ.get("WARM_START"):
    from fueldata.places import get_places

    get_places()
