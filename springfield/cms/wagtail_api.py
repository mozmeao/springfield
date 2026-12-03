# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Wagtail's v3 API, served only while the `WAGTAIL_API_ENABLED` waffle switch is on.

The switch lets the API be turned on for a working session and off again without a deploy.
No response is cacheable, so drafts never reach a shared cache and turning the switch on or off takes effect at once.
A catch-all route ends the URL patterns, so a miss anywhere under the API prefix is uncacheable too.
The copy endpoint is left out because it skips the hook that gives copied pages their own analytics IDs.
"""

import functools

from django.http import Http404, HttpResponseNotFound
from django.urls import re_path
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

import waffle
from wagtail.api.v3.urls import api
from wagtail.utils.urlpatterns import decorate_urlpatterns

WAGTAIL_API_SWITCH = "WAGTAIL_API_ENABLED"


def require_wagtail_api_switch(view_func):
    @functools.wraps(view_func)
    def switched_view(request, *args, **kwargs):
        # Raw switch_is_active, not springfield.base.waffle.switch, which treats a missing switch as on when DEV=True.
        if not waffle.switch_is_active(WAGTAIL_API_SWITCH):
            return HttpResponseNotFound()
        try:
            return view_func(request, *args, **kwargs)
        except Http404:
            # Returned rather than raised, so never_cache marks it too
            return HttpResponseNotFound()

    return switched_view


@csrf_exempt  # Like Ninja's views; otherwise CsrfViewMiddleware answers unsafe requests with an HTML 403 first
def api_not_found(request, *args, **kwargs):
    raise Http404


EXCLUDED_URL_NAMES = {"pages_actions_copy"}

app_name = api.urls_namespace
urlpatterns = [pattern for pattern in api.urls[0] if pattern.name not in EXCLUDED_URL_NAMES]
# Without this, unmatched paths fall through to the site 404, which CacheMiddleware makes cacheable
urlpatterns.append(re_path(r"", api_not_found, name="api_not_found"))
urlpatterns = decorate_urlpatterns(urlpatterns, require_wagtail_api_switch)
urlpatterns = decorate_urlpatterns(urlpatterns, never_cache)
