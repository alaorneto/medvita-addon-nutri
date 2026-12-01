from django.http import HttpResponse
from django.urls import path

from skeleton.web.views import tenant_page


@tenant_page()
def home(request, organization_id):
    return HttpResponse("nutri_reference")


app_name = "nutri_reference"
urlpatterns = [path("", home, name="home")]
