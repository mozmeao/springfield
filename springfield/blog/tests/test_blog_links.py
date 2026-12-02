# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.conf import settings
from django.template.loader import render_to_string
from django.test import RequestFactory
from django.utils import translation

import pytest
from bs4 import BeautifulSoup

from lib.l10n_utils import fluent_l10n


@pytest.mark.parametrize(
    "template",
    [
        "includes/navigation/menus/resources.html",
        "includes/footer/footer.html",
        "cms/includes/menus/resources.html",
        "cms/includes/flare-menus/resources.html",
        "cms/includes/flare-footer/resources.html",
        "cms/includes/wnp-footer.html",
    ],
)
@pytest.mark.parametrize("lang", ["en-US", "de"])
def test_nav_and_footer_link_to_the_blog_in_the_current_locale(template, lang):
    with translation.override(lang):
        html = render_to_string(
            template_name=template,
            context={
                "LANG": lang,
                "request": RequestFactory().get(f"/{lang}/"),
                "fluent_l10n": fluent_l10n([lang, "en"], settings.FLUENT_DEFAULT_FILES),
            },
        )

    # The flare nav component labels its links with data-cta-text, the other templates with data-link-text.
    soup = BeautifulSoup(html, "html.parser")
    links = soup.find_all("a", attrs={"data-link-text": "Blog"}) + soup.find_all("a", attrs={"data-cta-text": "Blog"})
    assert [link["href"] for link in links] == [f"/{lang}/blog/"]
