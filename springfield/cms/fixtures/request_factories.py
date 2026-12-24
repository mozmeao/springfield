# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpRequest
from django.test import RequestFactory
from django.urls import reverse

from wagtail.models import Page


def build_page_save_request(rf: RequestFactory, page: Page) -> HttpRequest:
    """Build a POST request for the CMS page edit view.

    RequestFactory skips middleware. Attach the session and message storage so hooks can add messages.
    """
    request = rf.post(reverse("wagtailadmin_pages:edit", args=[page.id]))
    SessionMiddleware(get_response=lambda incoming_request: None).process_request(request)
    MessageMiddleware(get_response=lambda incoming_request: None).process_request(request)
    return request
