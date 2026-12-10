import pytest

from fueldata.places import get_places


@pytest.fixture(scope="session")
def places():
    return get_places()
