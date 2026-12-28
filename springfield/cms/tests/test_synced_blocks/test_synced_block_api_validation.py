# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
from uuid import uuid4

from django.contrib.auth import get_user_model

import pytest
from waffle.testutils import override_switch
from wagtail.models import APIToken

from springfield.cms.tests.test_synced_blocks.conftest import section_item, synced_block_item
from springfield.cms.wagtail_api import WAGTAIL_API_SWITCH

pytestmark = [pytest.mark.django_db]

API_ROOT = "/api/v3-preview/"


@pytest.fixture
def api_headers():
    editor = get_user_model().objects.create_superuser(username="api-admin", email="api-admin@example.com", password="unused")
    _, token = APIToken.create_token(user=editor, name="test token")
    return {"Authorization": f"Bearer {token}"}


@override_switch(WAGTAIL_API_SWITCH, active=True)
@pytest.mark.parametrize("area, other_area", [("content", "upper_content"), ("upper_content", "content")])
def test_patch_rejects_duplicate_anchor_with_the_area_it_omits(client, api_headers, freeform_page_factory, synced_block_factory, area, other_area):
    snippet = synced_block_factory(section_item("Synced", anchor_id="shared-anchor"))
    page = freeform_page_factory(**{other_area: [synced_block_item(snippet)]})
    payload = {"meta": {"type": "cms.FreeFormPage2026"}, area: [{"type": "synced_block", "id": str(uuid4()), "value": snippet.pk}]}

    response = client.patch(f"{API_ROOT}pages/{page.id}/", data=json.dumps(payload), content_type="application/json", headers=api_headers)

    assert response.status_code == 422
    assert "shared-anchor" in response.content.decode()
    page.refresh_from_db()
    assert page.has_unpublished_changes is False
