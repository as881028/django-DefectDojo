"""Only two narrowly scoped, unauthenticated OIDC routes."""

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.http import HttpResponseRedirect
from django.urls import path
from django.utils import timezone
from mozilla_django_oidc.views import OIDCAuthenticationCallbackView, OIDCAuthenticationRequestView


logger = logging.getLogger(__name__)


class CallbackView(OIDCAuthenticationCallbackView):
    def login_success(self):
        response = super().login_success()
        self.request.session.set_expiry(timezone.now() + timedelta(seconds=900))
        return response

    def get(self, request):
        state = request.GET.get("state")
        entry = request.session.get("oidc_states", {}).get(state)
        if entry and time.time() - entry.get("added_on", 0) > 300:
            del request.session["oidc_states"][state]
            request.session.save()
            logger.warning("TSSO login denied: TSSO_STATE_EXPIRED")
            return HttpResponseRedirect(settings.LOGIN_REDIRECT_URL_FAILURE)
        if "error" in request.GET:
            logger.warning("TSSO login denied: TSSO_IDP_REJECTED")
        elif not state or "code" not in request.GET or entry is None:
            logger.warning("TSSO login denied: TSSO_CALLBACK_INVALID")
        return super().get(request)


urlpatterns = []
if getattr(settings, "TSSO_ENABLED", False):
    urlpatterns = [
        path("authenticate/", OIDCAuthenticationRequestView.as_view(), name="oidc_authentication_init"),
        path("callback/", CallbackView.as_view(), name="oidc_authentication_callback"),
    ]
