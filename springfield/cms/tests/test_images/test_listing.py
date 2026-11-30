# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import resolve, reverse

import pytest
from bs4 import BeautifulSoup
from wagtail.models import Locale, ReferenceIndex

from springfield.blog.models import BlogAuthor
from springfield.cms.images.views import SpringfieldImageIndexView
from springfield.cms.tests.factories import LocaleFactory, SimpleRichTextPageFactory

pytestmark = [pytest.mark.django_db]


def test_list_layout_renders_editable_rows_and_usage(admin_client, make_image, root_page):
    image = make_image()
    image.tags.add("brand")
    french = LocaleFactory(language_code="fr")
    english_page = SimpleRichTextPageFactory(parent=root_page, slug="firefox-home", title="Firefox Home", og_image=image)
    french_page = SimpleRichTextPageFactory(
        parent=root_page,
        slug="accueil-firefox",
        title="Accueil Firefox",
        locale=french,
        translation_key=english_page.translation_key,
        og_image=image,
    )
    author = BlogAuthor.objects.create(name="Ada", slug="ada", image=image, locale=Locale.get_default())
    for source in (english_page, french_page, author):
        ReferenceIndex.create_or_update_for_object(source)

    response = admin_client.get(reverse("wagtailimages:index"), {"layout": "list"})

    assert response.status_code == 200
    soup = BeautifulSoup(response.content, "html.parser")
    row = soup.select_one(f"form#image-inline-{image.pk}").find_parent("tr")
    assert [cell["data-inline-cell"] for cell in row.select("td[data-inline-cell]")] == [
        "title",
        "description",
        "is_decorative",
        "tags",
        "usage",
        "save",
    ]
    cells = row.find_all("td", recursive=False)
    assert cells[-3]["data-inline-cell"] == "save"
    assert cells[-2].get_text(strip=True) == "Root"
    assert row.select_one(f"input[name='image-{image.pk}-title']")["value"] == "Firefox logo"
    assert row.select_one(f"input[name='image-{image.pk}-tags']")["value"] == "brand"
    title_link = row.select_one("td[data-inline-cell='title'] a")
    assert title_link["href"] == reverse("wagtailimages:edit", args=[image.pk])
    assert title_link.get_text(strip=True) == "Firefox logo"
    assert row.select_one(f"textarea[name='image-{image.pk}-description']").get_text(strip=True) == "The Firefox logo"
    usage_items = row.select("td[data-inline-cell='usage'] li")
    assert usage_items[0].get_text(" ", strip=True) == "Firefox Home · 2 locales"
    assert usage_items[0].a["href"] == reverse("wagtailadmin_pages:edit", args=[english_page.pk])
    assert usage_items[1].get_text(" ", strip=True) == f"{author} Snippet"


def test_list_layout_renders_tag_header_help_text(admin_client, make_image, root_page):
    """The Tag field's help text should be in the header as a tippy tooltip, not in each cell."""
    image = make_image()

    response = admin_client.get(reverse("wagtailimages:index"), {"layout": "list"})

    assert response.status_code == 200
    soup = BeautifulSoup(response.content, "html.parser")

    # No help text for Tag field
    row = soup.select_one(f"form#image-inline-{image.pk}").find_parent("tr")
    assert row is not None
    tags_cell = row.select_one("td[data-inline-cell='tags']")
    assert tags_cell is not None
    field_help_text = tags_cell.select_one(".help")
    assert field_help_text is not None
    assert field_help_text.get_text(strip=True) == ""

    # Tag column header has help text
    tags_column_index = 5
    tags_header = soup.select("#listing-results th")[tags_column_index]
    assert tags_header.get_text(strip=True) == "Tags"
    help_text_button = tags_header.select_one("button[data-w-tooltip-content-value]")
    assert help_text_button is not None
    help_text = help_text_button["data-w-tooltip-content-value"]
    assert "Multi-word tags with spaces" in help_text


def test_list_layout_links_to_full_usage_beyond_five_groups(admin_client, make_image, root_page):
    image = make_image()
    for page_number in range(6):
        page = SimpleRichTextPageFactory(parent=root_page, slug=f"page-{page_number}", title=f"Page {page_number}", og_image=image)
        ReferenceIndex.create_or_update_for_object(page)
    unused_image = make_image(title="Unused logo")

    response = admin_client.get(reverse("wagtailimages:index"), {"layout": "list"})

    soup = BeautifulSoup(response.content, "html.parser")
    usage_cell = soup.select_one(f"form#image-inline-{image.pk}").find_parent("tr").select_one("td[data-inline-cell='usage']")
    assert len(usage_cell.select("li")) == 5
    assert usage_cell.select("a")[-1].get_text(strip=True) == "+1 more"
    assert usage_cell.select("a")[-1]["href"] == reverse("wagtailimages:image_usage", args=[image.pk])
    unused_usage_cell = soup.select_one(f"form#image-inline-{unused_image.pk}").find_parent("tr").select_one("td[data-inline-cell='usage']")
    assert unused_usage_cell.get_text(strip=True) == "Not used"


def test_grid_layout_renders_the_image_grid(admin_client, make_image):
    image = make_image()

    response = admin_client.get(reverse("wagtailimages:index"))

    soup = BeautifulSoup(response.content, "html.parser")
    assert soup.select_one("ul.listing.horiz.images") is not None
    assert image.title in soup.select_one("ul.listing.horiz.images figcaption").get_text()
    assert soup.select("[data-inline-form]") == []


def test_search_results_in_list_layout_are_served_by_our_view(admin_client, make_image):
    image = make_image()
    results_url = reverse("wagtailimages:index_results")

    response = admin_client.get(results_url, {"layout": "list", "q": "logo"})

    assert resolve(results_url).func.view_class is SpringfieldImageIndexView
    assert response.status_code == 200
    soup = BeautifulSoup(response.content, "html.parser")
    row = soup.select_one(f"form#image-inline-{image.pk}").find_parent("tr")
    assert row.select_one("td[data-inline-cell='usage']") is not None


def test_list_layout_query_count_does_not_grow_with_images(admin_client, make_image, root_page):
    default_locale = Locale.get_default()
    index_url = reverse("wagtailimages:index")
    image_numbers_per_round = [range(0, 2), range(2, 4)]
    query_counts = []
    for image_numbers in image_numbers_per_round:
        for image_number in image_numbers:
            image = make_image(title=f"Firefox logo {image_number}")
            image.get_rendition("max-165x165")
            page = SimpleRichTextPageFactory(parent=root_page, slug=f"page-{image_number}", title=f"Page {image_number}", og_image=image)
            author = BlogAuthor.objects.create(name=f"Author {image_number}", slug=f"author-{image_number}", image=image, locale=default_locale)
            ReferenceIndex.create_or_update_for_object(page)
            ReferenceIndex.create_or_update_for_object(author)
        admin_client.get(index_url, {"layout": "list"})  # warms per-process caches
        with CaptureQueriesContext(connection) as listing_queries:
            admin_client.get(index_url, {"layout": "list"})
        query_counts.append(len(listing_queries))

    two_images_query_count, four_images_query_count = query_counts
    assert four_images_query_count == two_images_query_count


def test_tag_filter_offers_every_image_tag_alphabetically(admin_client, make_image):
    popular_tag_names = [f"popular-{tag_number:02}" for tag_number in range(10)]
    for image_number in range(2):
        make_image(title=f"Popular image {image_number}").tags.add(*popular_tag_names)
    rare_image = make_image(title="Rare image")
    rare_image.tags.add("Zebra", "apple")

    response = admin_client.get(reverse("wagtailimages:index"), {"tag": "Zebra"})

    soup = BeautifulSoup(response.content, "html.parser")
    tag_choices = [checkbox["value"] for checkbox in soup.select("input[name='tag']")]
    assert tag_choices == ["apple", *popular_tag_names, "Zebra"]
    assert [image.pk for image in response.context["object_list"]] == [rare_image.pk]


def listed_image_pks(admin_client, **filters):
    response = admin_client.get(reverse("wagtailimages:index"), filters)
    assert response.status_code == 200
    return {image.pk for image in response.context["object_list"]}


@pytest.fixture
def usage_images(make_image, make_reference, root_page):
    """A dark image on an English page, and an image only the German translation of another page uses."""
    german = LocaleFactory(language_code="de")
    dark, german_only, unused = make_image(), make_image(), make_image()
    english_page = SimpleRichTextPageFactory(parent=root_page, slug="firefox-home")
    german_page = SimpleRichTextPageFactory(parent=root_page, slug="startseite", locale=german, translation_key=english_page.translation_key)
    make_reference(dark, english_page, "featured_image_dark_mode")
    make_reference(german_only, german_page, "og_image")
    return {"german": german, "english_page": english_page, "dark": dark, "german_only": german_only, "unused": unused}


def test_listing_filters_by_mode(admin_client, usage_images):
    assert listed_image_pks(admin_client, mode="dark") == {usage_images["dark"].pk}


def test_listing_filters_by_language(admin_client, usage_images):
    assert listed_image_pks(admin_client, language=usage_images["german"].pk) == {usage_images["german_only"].pk}


def test_listing_filters_by_page_tree(admin_client, usage_images):
    pks = listed_image_pks(admin_client, used_under=usage_images["english_page"].pk)
    assert pks == {usage_images["dark"].pk, usage_images["german_only"].pk}


def test_listing_filters_combine_independently(admin_client, usage_images, make_image, make_reference, root_page):
    dark_and_german = make_image()
    german_page = SimpleRichTextPageFactory(parent=root_page, slug="seite", locale=usage_images["german"])
    make_reference(dark_and_german, german_page, "featured_image_dark_mode")
    assert listed_image_pks(admin_client, mode="dark") == {usage_images["dark"].pk, dark_and_german.pk}
    assert listed_image_pks(admin_client, mode="dark", language=usage_images["german"].pk) == {dark_and_german.pk}


def test_listing_ignores_a_non_numeric_page_filter(admin_client):
    response = admin_client.get(reverse("wagtailimages:index"), {"used_under": "abc"})

    assert response.status_code == 200


def test_listing_renders_the_page_chooser(admin_client):
    response = admin_client.get(reverse("wagtailimages:index"))

    soup = BeautifulSoup(response.content, "html.parser")
    assert soup.select_one("input[name='used_under']") is not None
    assert soup.select_one("[data-chooser-url]") is not None


def test_language_filter_does_not_offer_the_default_locale(admin_client):
    german = LocaleFactory(language_code="de")
    response = admin_client.get(reverse("wagtailimages:index"))

    soup = BeautifulSoup(response.content, "html.parser")
    offered = {option["value"] for option in soup.select("select[name='language'] option") if option["value"]}
    assert offered == {str(german.pk)}
