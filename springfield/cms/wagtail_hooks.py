# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import json
from collections import defaultdict
from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.db.models import QuerySet
from django.shortcuts import redirect
from django.templatetags.static import static
from django.urls import path, reverse
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

import wagtail.admin.rich_text.editors.draftail.features as draftail_features
from draftjs_exporter.dom import DOM
from wagtail import hooks
from wagtail.admin.menu import Menu, MenuItem, SubmenuMenuItem
from wagtail.admin.rich_text.converters.html_to_contentstate import (
    ExternalLinkElementHandler,
    InlineEntityElementHandler,
    PageLinkElementHandler,
)
from wagtail.admin.ui.menus.pages import PageMenuItem
from wagtail.admin.ui.tables import Column, LiveStatusTagColumn, UpdatedAtColumn, UsageCountColumn
from wagtail.documents.rich_text import DocumentLinkHandler
from wagtail.documents.rich_text.contentstate import DocumentLinkElementHandler
from wagtail.fields import StreamField
from wagtail.images.views.chooser import viewset as image_chooser_viewset
from wagtail.models import Locale as WagtailLocale, Page, ReferenceIndex, TranslatableMixin
from wagtail.rich_text import LinkHandler
from wagtail.rich_text.pages import PageLinkHandler
from wagtail.snippets.models import register_snippet
from wagtail.snippets.views.chooser import ChooseResultsView, ChooseView, SnippetChooserViewSet
from wagtail.snippets.views.snippets import IndexView, SnippetViewSet
from wagtail.whitelist import check_url

from springfield.base.models import TranslatedPagePermission
from springfield.base.templatetags.helpers import css_bundle
from springfield.cms.admin_views import (
    ContentSearchView,
    RegenerateDocsView,
    UpdateSlugConfirmView,
    UpdateSlugView,
    WorkspaceView,
    create_translation_sharing_link,
)
from springfield.cms.admin_views.translation_management import SendToSmartlingBulkAction, SpringfieldPageTranslationsManageView
from springfield.cms.block_helpers import resolve_synced_block
from springfield.cms.blocks import SpringfieldStructValue, regenerate_analytics_ids
from springfield.cms.images.chooser import SpringfieldImageChooseResultsView, SpringfieldImageChooseView
from springfield.cms.images.tags import ImageTagViewSet
from springfield.cms.images.views import SpringfieldImageIndexView, SpringfieldImageUploadView, inline_edit_image
from springfield.cms.models import (
    AbstractSpringfieldCMSPage,
    ArticleDetailPage,
    BannerSnippet,
    FreeFormPage2026,
    NavigationSnippet,
    PartnerRepack,
    PencilBannerSnippet,
    PreFooterCTAFormSnippet,
    PreFooterCTASnippet,
    PretranslatedPhrase,
    QRCodeFloatingSnippet,
    QRCodeSnippet,
    ScrollToSeeMoreSnippet,
    SetAsDefaultSnippet,
    SmartWindowExplainerPage,
    SyncedBlockSnippet,
    Tag,
    WhatsNewPage2026,
)
from springfield.cms.routing.admin import build_signal_payload
from springfield.cms.routing.admin_views import RoutingRulesIndexView, RoutingSignalsReferenceView
from springfield.cms.utils import get_cms_environment
from springfield.cms.workspaces import workspaces_menu


@hooks.register("register_permissions")
def register_translated_page_permissions():
    return Permission.objects.filter(content_type=ContentType.objects.get_for_model(TranslatedPagePermission))


@hooks.register("register_admin_urls")
def register_cms_admin_urls():
    return [
        path("content-search/", ContentSearchView.as_view(), name="cms_content_search"),
        path("content-search/results/", ContentSearchView.as_view(results_only=True), name="cms_content_search_results"),
        path("pages/<int:page_id>/update-slug/", UpdateSlugView.as_view(), name="cms_page_update_slug"),
        path("pages/<int:page_id>/update-slug/confirm/", UpdateSlugConfirmView.as_view(), name="cms_page_update_slug_confirm"),
        path(
            "translation-draftsharing/<int:translation_id>/",
            create_translation_sharing_link,
            name="cms_translation_draftsharing_create",
        ),
        path("regenerate-docs/", RegenerateDocsView.as_view(), name="cms_regenerate_docs"),
    ]


@hooks.register("register_admin_urls", order=-1)
def register_image_listing_urls():
    """URLs for the image listing's inline editing and the image chooser's usage filters.

    Registered ahead of Wagtail's own image URLs, so any path here that Wagtail also serves
    resolves to the view registered here, while the wagtailimages URL names still reverse to it.
    """
    return [
        path("images/", SpringfieldImageIndexView.as_view(), name="cms_image_index"),
        path("images/results/", SpringfieldImageIndexView.as_view(results_only=True), name="cms_image_index_results"),
        path(
            "images/chooser/",
            image_chooser_viewset.construct_view(
                SpringfieldImageChooseView,
                icon=image_chooser_viewset.icon,
                page_title=image_chooser_viewset.choose_one_text,
                search_tab_label=image_chooser_viewset.search_tab_label,
                creation_tab_label=image_chooser_viewset.creation_tab_label,
            ),
            name="cms_image_chooser",
        ),
        path(
            "images/chooser/results/",
            image_chooser_viewset.construct_view(SpringfieldImageChooseResultsView),
            name="cms_image_chooser_results",
        ),
        path("images/<int:image_id>/inline-edit/", inline_edit_image, name="cms_image_inline_edit"),
        path("images/chooser/create/", image_chooser_viewset.construct_view(SpringfieldImageUploadView), name="cms_image_chooser_upload"),
    ]


@hooks.register("register_admin_urls", order=-1)
def register_manage_translations_url():
    """Springfield's "Manage Translations" view.

    Registered ahead of wagtail-localize-dashboard's URLs, so its path resolves to the subclass
    while the package's `manage_translations` URL name still reverses to it.
    """
    return [path("translations/manage/pages/<int:pk>/", SpringfieldPageTranslationsManageView.as_view(), name="cms_manage_translations")]


hooks.register("register_bulk_action", SendToSmartlingBulkAction)


@hooks.register("register_admin_viewset")
def register_image_tag_viewset():
    return ImageTagViewSet()


class PageUpdateSlugButton(PageMenuItem):
    label = "Update slug"
    icon_name = "link"
    url_name = "cms_page_update_slug"

    def is_shown(self, user):
        return self.page.permissions_for_user(user).can_publish()


@hooks.register("register_page_listing_more_buttons")
def register_update_slug_listing_button(page, user, next_url=None):
    # Priority 15 sits between Wagtail's Move (10) and Copy (20).
    yield PageUpdateSlugButton(page=page, priority=15)


@hooks.register("register_page_header_buttons")
def register_update_slug_header_button(page, user, view_name, next_url=None):
    # Priority 25 sits between Wagtail's Move (20) and Copy (30).
    yield PageUpdateSlugButton(page=page, priority=25)


@hooks.register("register_admin_menu_item")
def register_content_search_link():
    return MenuItem(
        "Search content",
        reverse("cms_content_search"),
        icon_name="search",
        order=2,
    )


class RegenerateDocsMenuItem(MenuItem):
    def is_shown(self, request):
        return not settings.PROD


@hooks.register("register_settings_menu_item")
def register_regenerate_docs_menu_item():
    return RegenerateDocsMenuItem(_("Regenerate Docs"), reverse("cms_regenerate_docs"), icon_name="resubmit", order=10000)


@hooks.register("register_admin_menu_item")
def register_task_queue_link():
    return MenuItem(
        "Task Queue",
        reverse("django_rq:home"),
        icon_name="tasks",
        order=80000,
    )


@hooks.register("register_admin_menu_item")
def register_django_admin_link():
    return MenuItem(
        "Django Admin",
        reverse("admin:index"),
        icon_name="tasks",
        order=80001,
    )


@hooks.register("insert_global_admin_css")
def global_admin_css():
    return mark_safe(css_bundle("wagtail-admin"))


@hooks.register("insert_global_admin_css")
def environment_admin_css():
    env = get_cms_environment()
    if env not in {"dev", "stage", "local"}:
        return ""
    return format_html('<link rel="stylesheet" href="{}">', static(f"css/cms/wagtail_admin_{env}.css"))


@hooks.register("insert_global_admin_js")
def relative_url_link_block_js():
    return format_html('<script src="{}"></script>', static("js/wagtailadmin-link-block.js"))


@hooks.register("insert_global_admin_js")
def image_alt_prefill_js():
    """Script that prefills an image's alt text field from its description."""
    return format_html('<script src="{}"></script>', static("js/wagtailadmin-image-alt-prefill.js"))


@hooks.register("insert_global_admin_js")
def image_inline_edit_js():
    """Script that saves rows of the image and image tag listings edited in place."""
    return format_html('<script src="{}"></script>', static("js/wagtailadmin-image-inline-edit.js"))


@hooks.register("insert_global_admin_js")
def video_optimizer_js():
    """Script that converts a picked video to a web-ready WebM before it is uploaded.

    Only the small init script loads on every admin page. It injects the encoder
    bundle once a video upload form is on the page, and takes that bundle's URL from
    the global below because a static file cannot build a hashed static URL itself.
    """
    # `<` is escaped so a static URL containing "</script>" can't break out of the
    # tag — json.dumps() does not do this itself.
    bundle_url = json.dumps(static("js/wagtailadmin-video-optimizer.js")).replace("<", "\\u003c")
    return format_html(
        '<script>window.VIDEO_OPTIMIZER_BUNDLE_URL = {};</script><script src="{}"></script>',
        mark_safe(bundle_url),
        static("js/wagtailadmin-video-optimizer-init.js"),
    )


@hooks.register("insert_global_admin_js")
def mark_locale_roles_in_admin():
    """Adds role badges next to locale names on the locales list page.

    Injects two maps for the static JS file to read: WAGTAIL_LOCALE_ALIAS_MAP for
    alias locales ('alias → X'), and WAGTAIL_LOCALE_NOTE_MAP for locales no vendor
    translates, so editors know not to queue a Smartling job for them. A locale can
    carry both badges: the two facts are independent.
    """

    fallback_locales = getattr(settings, "FALLBACK_LOCALES", {})
    alias_rows = WagtailLocale.objects.filter(language_code__in=fallback_locales.keys()).values_list("id", "language_code")
    alias_id_map = {id: fallback_locales[code] for id, code in alias_rows}

    excluded_codes = getattr(settings, "SMARTLING_EXCLUDED_LOCALES", [])
    excluded_ids = WagtailLocale.objects.filter(language_code__in=excluded_codes).values_list("id", flat=True)
    note_id_map = {locale_id: "not sent to Smartling" for locale_id in excluded_ids}

    if not alias_id_map and not note_id_map:
        return ""

    return mark_safe(
        f"<script>window.WAGTAIL_LOCALE_ALIAS_MAP = {json.dumps(alias_id_map)};"
        f"window.WAGTAIL_LOCALE_NOTE_MAP = {json.dumps(note_id_map)};</script>"
        f'<script src="{static("js/wagtailadmin-locale-badges.js")}"></script>'
    )


# The shared "User Routing" sidebar submenu. Items are contributed via the register
# hook so later commits (the Signals reference page) can add to the same submenu.
user_routing_menu = Menu(register_hook_name="register_user_routing_menu_item")


@hooks.register("register_admin_urls")
def register_routing_admin_urls():
    return [
        path("user-routing/rules/", RoutingRulesIndexView.as_view(), name="cms_routing_rules"),
        path("user-routing/signals/", RoutingSignalsReferenceView.as_view(), name="cms_routing_signals"),
    ]


@hooks.register("register_admin_menu_item")
def register_user_routing_menu():
    return SubmenuMenuItem("User Routing", user_routing_menu, icon_name="list-ul", order=8000)


@hooks.register("register_user_routing_menu_item")
def register_routing_rules_menu_item():
    return MenuItem("Rules", reverse("cms_routing_rules"), icon_name="list-ul")


@hooks.register("register_user_routing_menu_item")
def register_routing_signals_menu_item():
    return MenuItem("Signals reference", reverse("cms_routing_signals"), icon_name="help")


@hooks.register("insert_editor_js")
def routing_condition_help_js():
    """Deliver the registry payload + condition-help JS to the page editor.

    Injects the localized signal payload as a global, then loads the static JS that
    renders dynamic help beneath the expected-value field on signal selection.
    """
    # `<` is escaped so a translated signal description containing "</script>" can't break
    # out of the tag — json.dumps() does not do this itself.
    payload = json.dumps(build_signal_payload()).replace("<", "\\u003c")
    return mark_safe(
        f'<script>window.ROUTING_SIGNAL_PAYLOAD = {payload};</script><script src="{static("js/wagtailadmin-routing-help.js")}"></script>'
    )


@hooks.register("insert_global_admin_js")
def translation_except_aliases_js():
    """Deliver the "Select all except aliases" script for locale checkboxes.

    Global because wagtail-localize's "Translate" form doesn't render form media; the
    script does nothing on pages without its checkboxes.
    """
    return format_html('<script src="{}"></script>', static("js/wagtailadmin-except-aliases-checkbox.js"))


@hooks.register("insert_global_admin_js")
def translation_draftsharing_js():
    """Deliver the script that moves the draft sharing button into the translation editor.

    Loaded on every admin page; the script does nothing unless the editor rendered the
    button template.
    """
    return format_html('<script type="module" src="{}"></script>', static("js/wagtailadmin-translation-draftsharing.js"))


class FXAEntityElementHandler(InlineEntityElementHandler):
    """
    Database HTML to Draft.js ContentState.
    Converts the <fxa> tag into an FXA entity, with the right data.
    """

    mutability = "MUTABLE"

    def get_attribute_data(self, attrs):
        return {"uid": attrs.get("data-cta-uid")}


def fxa_entity_decorator(props):
    """
    Draft.js ContentState to database HTML.
    Converts the FXA entities into an <fxa> tag.
    """
    return DOM.create_element(
        "fxa",
        {
            "data-cta-uid": props.get("uid", str(uuid4())),
        },
        props["children"],
    )


@hooks.register("register_rich_text_features")
def register_fxa(features):
    """
    Register the FXA rich text feature, which adds support for the <fxa> tag.
    Since the Firefox Account link requires the request context (like UTM parameters) to be
    rendered correctly, the tag itself does not contain a URL. Instead, the URL is
    constructed by the `richtext` template filter (springfield/cms/templatetags/cms_tags.py),
    which replaces the <fxa> tag with the appropriate <a> tag.
    """
    feature = "fxa"
    type_ = "FXA"
    tag = "fxa"

    control = {
        "type": type_,
        "icon": [
            (
                "M464.31 577.275c70.336-69.719 183.72-69.719 254.055 0 62.448 62.45 70.848 160.798 19.896 "
                "232.934l-1.225 1.224c-12.447 18.672-37.343 22.447-56.014 9.948-17.447-13.672-22.447-38.618 "
                "-8.724-56.014l1.225-1.276c28.56-40.077 23.804-94.959-11.224-129.526-38.567-39.843-102.08 "
                "-39.843-141.974 0L380.85 774.09c-39.843 38.568-39.843 102.132 0 141.975 34.876 34.365 89.26 "
                "39.078 129.527 11.223l1.224-2.55c18.723-12.448 43.618-8.673 56.117 9.998 12.396 17.447 8.672 "
                "42.343-8.775 56.066l-2.5 1.224c-71.677 50.909-169.663 42.491-231.607-19.896-70.17-69.005-71.114 "
                "-181.828-2.109-251.997q1.045-1.063 2.109-2.108zM831.72 886.17c-69.02 70.155-181.842 71.076-251.998 "
                "2.057q-1.036-1.02-2.056-2.057c-62.432-61.939-70.872-159.959-19.947-231.659l1.224-1.275c12.448-18.671 "
                "37.394-22.396 56.066-9.948 17.838 12.836 21.893 37.702 9.057 55.54q-.19.265-.385.526l-1.224 1.224c-28.524 "
                "40.105-23.772 94.974 11.223 129.578 38.618 39.791 102.132 39.791 141.975 0L915.18 690.63c39.791-39.843 "
                "39.791-103.407 0-141.975-34.604-34.994-89.473-39.747-129.578-11.223l-1.225 1.224c-17.6 13.114-42.498 "
                "9.478-55.611-8.122a41 41 0 0 1-.403-.55c-12.481-18.038-8.672-42.688 8.672-56.116l2.551-1.225c71.69-50.895 "
                "169.676-42.456 231.608 19.947 70.155 69.02 71.076 181.842 2.057 251.998q-1.02 1.036-2.057 2.056L831.771 886.17z"
            ),
            "M0 498.744V0h148.898l103.361 347.672h20.965L376.585 0H526.21v498.744h-82.404V69.388h-20.238 "
            "L297.803 498.744h-73.01L99.748 69.388H79.51v429.356z",
        ],
        "description": "Mozilla Account link",
        "element": "fxa",
    }

    features.register_editor_plugin(
        "draftail",
        feature,
        draftail_features.EntityFeature(control, js=["js/wagtailadmin-fxa.js"]),
    )

    db_conversion = {
        "from_database_format": {tag: FXAEntityElementHandler(type_)},
        "to_database_format": {"entity_decorators": {type_: fxa_entity_decorator}},
    }
    features.register_converter_rule("contentstate", feature, db_conversion)

    if feature not in features.default_features:
        features.default_features.append(feature)


class FXLogoEntityElementHandler(InlineEntityElementHandler):
    """
    Database HTML to Draft.js ContentState.
    Converts the <span class="fl-fx-logo"> tag into an FX-LOGO entity.
    """

    mutability = "IMMUTABLE"

    def get_attribute_data(self, attrs):
        """
        Return a minimal data dict. Returning completely empty dict might cause issues.
        """
        return {"logo": True}


def fx_logo_entity_decorator(props):
    """
    Draft.js ContentState to database HTML.
    Converts the FX-LOGO entities into a <span class="fl-fx-logo"> tag.
    The entity will contain a space character as placeholder text.
    """
    return DOM.create_element("span", {"class": "fl-fx-logo"}, props["children"])


@hooks.register("register_rich_text_features")
def register_firefox_logo_feature(features):
    """
    Registering the `fx-logo` feature, which adds a span with the Firefox logo to the text.
    Uses an entity approach since it's a standalone inline element without user text content.
    """
    feature_name = "fx-logo"
    type_ = "FX-LOGO"

    control = {
        "type": type_,
        "description": "Firefox Logo",
        "icon": [
            (
                "M 952.053 342.265 c -21.4912 -51.692 -65.0189 -107.503 -99.197 -125.141 c "
                "27.8182 54.5253 43.9186 109.242 50.0707 150.068 c 0 0.0823 0.0309 0.2798 0.0967 "
                "0.823 c -55.9141 -139.363 -150.724 -195.565 -228.155 -317.917 c -3.9093 -6.1891 "
                "-7.829 -12.3906 -11.6479 -18.9295 c -1.9453 -3.339 -3.7613 -6.7516 -5.4443 "
                "-10.2302 c -3.209 -6.2073 -5.6844 -12.767 -7.3763 -19.5468 c 0.0256 -0.6661 -0.4621"
                " -1.2413 -1.1234 -1.3251 c -0.3029 -0.089 -0.625 -0.089 -0.9279 0 c -0.0679 0.0226 "
                "-0.1729 0.1049 -0.2448 0.1337 c -0.1091 0.0412 -0.2469 0.142 -0.3621 0.1955 c "
                "0.0535 -0.0741 0.1708 -0.2407 0.2058 -0.2778 c -109.95 64.4016 -155.525 177.141 "
                "-167.243 248.903 c -33.9713 1.9299 -67.2471 10.4214 -97.9892 25.0055 c -5.7911 2.8652"
                " -8.4898 9.6361 -6.257 15.6992 c 2.2405 6.4804 9.3102 9.9175 15.7906 7.6771 c 0.3613 "
                "-0.1249 0.7167 -0.2665 1.0649 -0.4242 c 26.8217 -12.6554 55.7642 -20.2091 85.3496 "
                "-22.2751 c 0.9629 -0.0679 1.9279 -0.1276 2.8909 -0.2058 c 4.0642 -0.2474 8.134 "
                "-0.3921 12.2055 -0.4341 c 24.0062 -0.1672 47.9102 3.1434 70.9673 9.8289 c 1.3456 "
                "0.3951 2.6646 0.8518 4.004 1.2675 c 3.8291 1.1708 7.6291 2.4346 11.3968 3.79 c 2.7566 "
                "1.0244 5.495 2.0972 8.2138 3.218 c 2.2098 0.893 4.4197 1.786 6.5965 2.7386 c 3.3964 "
                "1.5052 6.758 3.0879 10.082 4.7468 c 1.5288 0.7572 3.0554 1.5123 4.5616 2.2983 c 3.2453 "
                "1.703 6.4524 3.4777 9.6191 5.3229 c 2.044 1.1856 4.0688 2.4039 6.0739 3.6542 c 35.819 "
                "22.1595 65.5419 52.9072 86.475 89.4565 c -26.4047 -18.5489 -73.6812 -36.8673 -119.229 "
                "-28.9457 c 177.857 88.9153 130.108 395.107 -116.345 383.545 c -21.9473 -0.8943 -43.6362 "
                "-5.0773 -64.3419 -12.4091 c -4.8974 -1.8395 -9.7409 -3.8197 -14.5243 -5.9381 c -2.7901 "
                "-1.2716 -5.578 -2.5576 -8.3352 -3.9814 c -60.3873 -31.209 -110.25 -90.1889 -116.48 "
                "-161.813 c 0 0 22.8245 -85.0491 163.438 -85.0491 c 15.2012 0 58.6569 -42.4145 59.4635 "
                "-54.7166 c -0.1852 -4.0184 -86.2467 -38.25 -119.797 -71.3067 c -17.9296 -17.6641 "
                "-26.4417 -26.1783 -33.9785 -32.5691 c -4.0908 -3.4535 -8.3666 -6.6818 -12.8083 -9.6705 "
                "c -11.272 -39.4316 -11.7516 -81.1663 -1.3889 -120.847 c -50.7949 23.1311 -90.3062 59.6918 "
                "-119.028 91.9728 h -0.2284 c -19.6044 -24.8286 -18.2197 -106.732 -17.1024 -123.832 c "
                "-0.2346 -1.0617 -14.6231 7.4689 -16.5099 8.7528 c -17.2967 12.348 -33.4676 26.2013 "
                "-48.3238 41.3981 c -16.9049 17.1428 -32.351 35.6653 -46.1778 55.375 c 0 0.0247 -0.0144 "
                "0.0514 -0.0226 0.0761 c 0 -0.0247 0.0144 -0.0514 0.0226 -0.0782 c -31.7959 45.0629 -54.345 "
                "95.9808 -66.3439 149.811 c -0.1193 0.5453 -4.7118 20.6867 -8.0656 45.5687 c -0.569 3.87 "
                "-1.0964 7.746 -1.5823 11.6273 c -1.1481 7.4813 -2.0411 15.6375 -2.9217 28.3264 c -0.0391 "
                "0.4918 -0.0638 0.9753 -0.0988 1.465 c -0.367 5.4811 -0.6969 10.9646 -0.9897 16.4502 c 0 "
                "0.8456 -0.0514 1.679 -0.0514 2.5246 c 0 273.056 221.393 494.411 494.481 494.411 c 244.572 "
                "0 447.64 -177.543 487.399 -410.75 c 0.8375 -6.327 1.5061 -12.691 2.2469 -19.0735 c 9.829 "
                "-84.7919 -1.0905 -173.915 -32.0732 -248.444 h 0 Z"
            ),
        ],
    }

    # Register the Draftail plugin as an entity feature
    # Using js parameter to provide custom source for insertion without text selection
    features.register_editor_plugin(
        "draftail",
        feature_name,
        draftail_features.EntityFeature(
            control,
            js=["js/wagtailadmin-fx-logo.js"],
        ),
    )

    # Configure the content transform from the DB to the editor and back.
    db_conversion = {
        "from_database_format": {
            "span[class=fl-fx-logo]": FXLogoEntityElementHandler(type_),
        },
        "to_database_format": {
            "entity_decorators": {
                type_: fx_logo_entity_decorator,
            }
        },
    }

    # Register the content transformation conversion.
    features.register_converter_rule("contentstate", feature_name, db_conversion)

    # Add the feature to the default features list to make it available
    # on rich text fields that do not specify an explicit 'features' list
    features.default_features.append(feature_name)


class ExternalLinkHandler(LinkHandler):
    """
    Extend the default LinkHandler to add support for a uid attribute on external links.
    <a href="{URL}" uid="{UID}"> -> <a href="{URL}" data-cta-uid="{UID}">
    """

    identifier = "external"

    @classmethod
    def expand_db_attributes(cls, attrs):
        href = escape(attrs.get("href", ""))
        uid = attrs.get("uid", "")
        uid_attr = f' data-cta-uid="{escape(uid)}"' if uid else ""
        if href and check_url(href):
            return f'<a href="{href}"{uid_attr}>'
        return f"<a{uid_attr}>"


class UIDPageLinkHandler(PageLinkHandler):
    """
    Extend the default PageLinkHandler to add support for a uid attribute on page links.
    <a id="{PAGE_ID}" uid="{UID}"> -> <a href="{PAGE_URL}" data-cta-uid="{UID}">
    """

    @classmethod
    def expand_db_attributes_many(cls, attrs_list):
        pages = cls.get_many(attrs_list)
        result = []
        for attrs, page in zip(attrs_list, pages):
            uid = attrs.get("uid", "")
            uid_attr = f' data-cta-uid="{escape(uid)}"' if uid else ""
            if page:
                result.append(f'<a href="{escape(page.localized.url)}"{uid_attr}>')
            else:
                result.append("<a>")
        return result


class UIDExternalLinkElementHandler(ExternalLinkElementHandler):
    """
    Extend the default ExternalLinkElementHandler to preserve the uid attribute when
    converting from DB HTML to Draft.js
    """

    def get_attribute_data(self, attrs):
        data = super().get_attribute_data(attrs)
        if uid := attrs.get("uid"):
            data["uid"] = uid
        return data


class UIDPageLinkElementHandler(PageLinkElementHandler):
    """
    Extend the default PageLinkElementHandler to preserve the uid attribute when
    converting from DB HTML to Draft.js
    """

    def get_attribute_data(self, attrs):
        data = super().get_attribute_data(attrs)
        if uid := attrs.get("uid"):
            data["uid"] = uid
        return data


class UIDDocumentLinkHandler(DocumentLinkHandler):
    """
    Extend the default DocumentLinkHandler to add support for a uid attribute on document links.
    <a id="{DOC_ID}" linktype="document" uid="{UID}"> -> <a href="{DOC_URL}" data-cta-uid="{UID}">
    """

    @classmethod
    def expand_db_attributes_many(cls, attrs_list):
        docs = cls.get_many(attrs_list)
        result = []
        for attrs, doc in zip(attrs_list, docs):
            uid = attrs.get("uid", "")
            uid_attr = f' data-cta-uid="{escape(uid)}"' if uid else ""
            if doc:
                result.append(f'<a href="{escape(doc.url)}"{uid_attr}>')
            else:
                result.append("<a>")
        return result


class UIDDocumentLinkElementHandler(DocumentLinkElementHandler):
    """
    Extend the default DocumentLinkElementHandler to preserve the uid attribute when
    converting from DB HTML to Draft.js
    """

    def get_attribute_data(self, attrs):
        data = super().get_attribute_data(attrs)
        if uid := attrs.get("uid"):
            data["uid"] = uid
        return data


def uid_link_entity(props):
    """
    Draft.js → DB HTML: restore uid attribute or generate one if missing.
    """
    id_ = props.get("id")
    link_props = {"uid": props.get("uid") or str(uuid4())}

    if id_ is not None:
        link_props["linktype"] = "page"
        link_props["id"] = id_
    else:
        link_props["href"] = check_url(props.get("url"))

    return DOM.create_element("a", link_props, props["children"])


def uid_document_link_entity(props):
    """
    Draft.js → DB HTML: restore uid attribute on document links or generate one if missing.
    """
    return DOM.create_element(
        "a",
        {
            "linktype": "document",
            "id": props.get("id"),
            "uid": props.get("uid") or str(uuid4()),
        },
        props["children"],
    )


@hooks.register("register_rich_text_features")
def register_uid_link_handlers(features):
    """
    Ensure every rich text link carries a stable uid attribute.

    Two things are registered per link type:
    - Link type handlers that emit data-cta-uid in rendered HTML.
    - Replacements for Wagtail's built-in contentstate converters so that uid
      survives the DB → Draftail editor → DB round-trip; new links get a fresh
      UUID on first save.
    """
    # Render-time: add data-cta-uid to <a> tags in the output HTML.
    features.register_link_type(ExternalLinkHandler)
    features.register_link_type(UIDPageLinkHandler)
    features.register_link_type(UIDDocumentLinkHandler)

    # Editor round-trip: override the "link" contentstate converter so that
    # uid survives the DB → Draft.js → DB cycle. Our hook runs after
    # wagtail.admin's register_core_features (springfield.cms is later in
    # INSTALLED_APPS), so this registration replaces the built-in one.
    features.register_converter_rule(
        "contentstate",
        "link",
        {
            "from_database_format": {
                "a[href]": UIDExternalLinkElementHandler("LINK"),
                'a[linktype="page"]': UIDPageLinkElementHandler("LINK"),
            },
            "to_database_format": {"entity_decorators": {"LINK": uid_link_entity}},
        },
    )

    # Override the "document-link" contentstate converter for the same reason.
    features.register_converter_rule(
        "contentstate",
        "document-link",
        {
            "from_database_format": {
                'a[linktype="document"]': UIDDocumentLinkElementHandler("DOCUMENT"),
            },
            "to_database_format": {"entity_decorators": {"DOCUMENT": uid_document_link_entity}},
        },
    )


class LocaleDefaultingIndexView(IndexView):
    """
    Snippet IndexView that defaults to the default locale (en-US) when the
    `locale` query parameter is absent from the URL, matching the page tree's
    behaviour.

    When `locale` is present in the request, we treat it as an explicit editor
    decision, so we do NOT redirect. This includes the 'locale=' value Wagtail's
    LocaleFilter uses for the "All locales" choice.

    Our logic is only used:
        - for models that are translatable AND
        - when WAGTAIL_I18N_ENABLED AND
        - NOT for results_only requests (this is used for the inline filter form
         (which re-fetches without a `locale=` key when "All" is picked))
    """

    def dispatch(self, request, *args, **kwargs):
        if (
            self.model
            and issubclass(self.model, TranslatableMixin)
            and getattr(settings, "WAGTAIL_I18N_ENABLED", False)
            # IMPORTANT: key-presence check, NOT truthy check. An empty string
            # `?locale=` is Wagtail's LocaleFilter "All locales" choice; we
            # must not redirect it back to en-US.
            and "locale" not in request.GET
            # Wagtail's BaseListingView.results_only marks the AJAX endpoint
            # that the inline filter form re-fetches on every change. See
            # wagtail/admin/views/generic/base.py `BaseListingView`.
            and not self.results_only
        ):
            default = WagtailLocale.get_default()
            if default:
                query = request.GET.copy()
                query["locale"] = default.language_code
                return redirect(f"{request.path}?{query.urlencode()}")
        return super().dispatch(request, *args, **kwargs)


class LocaleDefaultingSnippetViewSet(SnippetViewSet):
    index_view_class = LocaleDefaultingIndexView


class PretranslatedPhraseViewSet(LocaleDefaultingSnippetViewSet):
    model = PretranslatedPhrase
    menu_label = "Phrases"
    list_display = ["label", "locale", "live"]
    search_fields = ["label"]


class PreFooterCTASnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = PreFooterCTASnippet
    list_display = ["label", "locale", "live"]


class PreFooterCTAFormSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = PreFooterCTAFormSnippet
    # `heading` is a RichTextField — use the `heading_plain` method on the model
    # to strip HTML tags so the listing column is readable.
    list_display = ["heading_plain", "locale", "live"]


class BannerSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = BannerSnippet
    # `heading` is a RichTextField — use the `heading_plain` method on the model
    # to strip HTML tags so the listing column is readable.
    list_display = ["heading_plain", "locale", "live"]


class TagViewSet(LocaleDefaultingSnippetViewSet):
    model = Tag
    list_display = ["name", "locale", "live"]


class QRCodeSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = QRCodeSnippet
    # `heading` is a RichTextField — use the `heading_plain` method on the model
    # to strip HTML tags so the listing column is readable.
    list_display = ["heading_plain", "locale", "live"]


class SetAsDefaultSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = SetAsDefaultSnippet
    list_display = ["heading_text", "locale", "live"]


class QRCodeFloatingSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = QRCodeFloatingSnippet
    # `heading` is a RichTextField — use the `heading_plain` method on the model
    # to strip HTML tags so the listing column is readable.
    list_display = ["heading_plain", "locale", "live"]


class ScrollToSeeMoreSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = ScrollToSeeMoreSnippet
    list_display = ["text", "locale", "live"]


class NavigationSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = NavigationSnippet
    list_display = ["name", "locale", "is_default", "live"]
    search_fields = ["name"]


class PencilBannerSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = PencilBannerSnippet
    # `title` is a RichTextField — use the `title_plain` method on the model
    # to strip HTML tags so the listing column is readable.
    list_display = ["title_plain", "locale", "live"]


def get_pages_usage_for_snippets(snippets):
    """The ids of the pages referencing each snippet, keyed by the snippet's pk as a string."""
    pages = defaultdict(set)
    for to_object_id, object_id in ReferenceIndex.get_references_to_in_bulk(snippets).values_list("to_object_id", "object_id"):
        pages[to_object_id].add(object_id)
    return pages


def get_synced_block_translations(snippets):
    """Every translation of the given synced blocks, the given ones included."""
    translation_keys = {snippet.translation_key for snippet in snippets}
    return list(SyncedBlockSnippet.objects.filter(translation_key__in=translation_keys).only("translation_key", "locale"))


class SyncedBlockIndexView(LocaleDefaultingIndexView):
    def get_table(self, object_list):
        # Translated pages keep referencing the default-locale snippet, so usage is counted
        # across all translations of a synced block and a page placing it twice counts once.
        translations = get_synced_block_translations(object_list)
        pages_by_snippet = get_pages_usage_for_snippets(translations)
        default_locale_id = WagtailLocale.get_default().pk
        pages_by_translation_key = defaultdict(set)
        default_locale_pks = {}
        for translation in translations:
            pages_by_translation_key[translation.translation_key] |= pages_by_snippet[str(translation.pk)]
            if translation.locale_id == default_locale_id:
                default_locale_pks[translation.translation_key] = translation.pk
        for snippet in object_list:
            snippet.usage_count = len(pages_by_translation_key[snippet.translation_key])
            # shortcut: links to the default-locale snippet's usage page, which misses pages that chose a
            # translation directly; list every translation's references in a custom usage view if editors need them.
            usage_pk = default_locale_pks.get(snippet.translation_key, snippet.pk)
            snippet.usage_url = reverse("wagtailsnippets_cms_syncedblocksnippet:usage", args=[usage_pk])
        return super().get_table(object_list)


class LiveSyncedBlocksMixin:
    """Lists only live synced blocks, since pages reject unpublished snippets on save."""

    def get_object_list(self) -> QuerySet[SyncedBlockSnippet]:
        return super().get_object_list().live()


class SyncedBlockChooseView(LiveSyncedBlocksMixin, ChooseView):
    pass


class SyncedBlockChooseResultsView(LiveSyncedBlocksMixin, ChooseResultsView):
    pass


class SyncedBlockChooserViewSet(SnippetChooserViewSet):
    """Lists only live synced blocks, of one block type when the chooser URL has ``?block_type=``."""

    choose_view_class = SyncedBlockChooseView
    choose_results_view_class = SyncedBlockChooseResultsView
    preserve_url_parameters = [*SnippetChooserViewSet.preserve_url_parameters, "block_type"]
    url_filter_parameters = ["block_type"]


class SyncedBlockSnippetViewSet(LocaleDefaultingSnippetViewSet):
    model = SyncedBlockSnippet
    index_view_class = SyncedBlockIndexView
    chooser_viewset_class = SyncedBlockChooserViewSet
    menu_label = "Synced blocks"
    list_display = [
        "name",
        Column("block_type_label", label="Block type"),
        "locale",
        LiveStatusTagColumn(),
        UsageCountColumn("usage_count", label="Usage"),
    ]
    search_fields = ["name"]


class PartnerRepackViewSet(SnippetViewSet):
    model = PartnerRepack
    menu_label = "Partner downloads"
    icon = "download"
    list_display = ["name", "slug", "systems", LiveStatusTagColumn(), UpdatedAtColumn()]
    search_fields = ["name", "slug"]


@hooks.register("after_create_snippet")
@hooks.register("after_edit_snippet")
def tell_editors_when_partner_downloads_reach_visitors(request, instance):
    """Add, under Wagtail's publish message, how long a published partner download takes to reach visitors."""
    if isinstance(instance, PartnerRepack) and "action-publish" in request.POST:
        messages.success(request, "Visitors see the change within about 20 minutes.")


for _viewset in (
    PretranslatedPhraseViewSet,
    PreFooterCTASnippetViewSet,
    PreFooterCTAFormSnippetViewSet,
    BannerSnippetViewSet,
    TagViewSet,
    QRCodeSnippetViewSet,
    SetAsDefaultSnippetViewSet,
    QRCodeFloatingSnippetViewSet,
    ScrollToSeeMoreSnippetViewSet,
    PencilBannerSnippetViewSet,
    NavigationSnippetViewSet,
    SyncedBlockSnippetViewSet,
    PartnerRepackViewSet,
):
    register_snippet(_viewset)


@hooks.register("after_copy_page")
def regenerate_analytics_ids_on_copy(request, page, new_page):
    """Give freshly copied pages their own analytics IDs so duplicated pages don't
    share tracking UUIDs with their source.

    Runs for every admin "Copy page" action (the admin view uses ``CopyPageAction``
    directly, so overriding ``Page.copy()`` would not catch it). Skipped when:

    * the editor ticked "Keep analytics IDs" on the copy form (opt-out), or
    * the copy is an alias, which must mirror its original exactly.

    Applies to the copied page and every copied descendant, since recursive copies
    build subpages without calling ``Page.copy()`` either.
    """
    post = getattr(request, "POST", {})
    user = getattr(request, "user", None)

    if post.get("keep_analytics_ids"):
        return
    if new_page.alias_of_id:
        return

    for copied_page in new_page.get_descendants(inclusive=True).specific():
        if not isinstance(copied_page, AbstractSpringfieldCMSPage):
            continue

        stream_fields = [field for field in copied_page._meta.get_fields() if isinstance(field, StreamField)]
        if not stream_fields and not copied_page.analytics_id_fields:
            continue

        for field in stream_fields:
            setattr(copied_page, field.name, regenerate_analytics_ids(getattr(copied_page, field.name)))

        # Some page types keep analytics IDs in their own fields
        for field_name in copied_page.analytics_id_fields:
            setattr(copied_page, field_name, uuid4())

        copied_page.save()
        revision = copied_page.save_revision(user=user) if user else copied_page.save_revision()
        if copied_page.live:
            if user:
                revision.publish(user=user)
            else:
                revision.publish()


# The page types whose free form content stream supplies the page's h1. SmartWindowPage
# is absent on purpose: it renders the same blocks below its own h1, starting at h2.
FREEFORM_H1_PAGE_TYPES = (FreeFormPage2026, SmartWindowExplainerPage, WhatsNewPage2026)


def leading_conditional_blocks(page):
    """The conditional heading blocks at the top of `page`, each of which renders as an h1.

    The run ends at the first heading block shown to everyone, since that block takes
    the page's only h1 and every heading block after it drops to h2.
    """
    leading = []
    if isinstance(page, ArticleDetailPage):
        # Landing content and article text never take an h1, so only the hero can lead.
        blocks = list(page.hero or [])
    else:
        blocks = list(page.upper_content) + list(page.content)
    for block in blocks:
        resolved = resolve_synced_block(block)
        if not resolved:
            continue
        if not (isinstance(resolved.value, SpringfieldStructValue) and resolved.value.has_heading):
            continue
        if not resolved.value.has_display_conditions:
            break
        leading.append(resolved)
    return leading


@hooks.register("after_create_page")
@hooks.register("after_edit_page")
def warn_about_leading_conditional_blocks(request, page):
    """Warn the editor when the blocks at the top of the page are all conditional.

    Each of them renders as an h1, so overlapping conditions show a visitor more than
    one h1 and gaps leave a visitor with none. The check cannot tell the two apart, so
    it flags the shape and leaves the judgement to the editor.
    """
    if not isinstance(page, (*FREEFORM_H1_PAGE_TYPES, ArticleDetailPage)):
        return

    count = len(leading_conditional_blocks(page))
    if not count:
        return

    messages.warning(
        request,
        f"This page leads with {count} conditional {'block' if count == 1 else 'blocks'}, so each one renders as an h1. "
        "Check that their display conditions cover every visitor exactly once — overlapping conditions show more than "
        "one h1, and gaps leave visitors with none.",
    )


@hooks.register("before_delete_snippet")
def protect_used_synced_blocks(request, instances):
    """Refuse to delete a synced block that pages still reference, since they would lose the block in
    every language, and warn before deleting a translation, since its pages fall back to another language."""
    if not instances or not isinstance(instances[0], SyncedBlockSnippet):
        return None

    pages_by_snippet = get_pages_usage_for_snippets(instances)
    used_snippets = [snippet for snippet in instances if pages_by_snippet[str(snippet.pk)]]
    for snippet in used_snippets:
        page_count = len(pages_by_snippet[str(snippet.pk)])
        messages.error(
            request,
            f'"{snippet}" is used on {page_count} page{"" if page_count == 1 else "s"}. Remove it from those pages before deleting it.',
        )
    if used_snippets:
        return redirect("wagtailsnippets_cms_syncedblocksnippet:list")

    if request.method == "GET":
        translations = get_synced_block_translations(instances)
        pages_by_translation = get_pages_usage_for_snippets(translations)
        used_translation_keys = {translation.translation_key for translation in translations if pages_by_translation[str(translation.pk)]}
        for snippet in instances:
            if snippet.translation_key in used_translation_keys:
                messages.warning(
                    request,
                    f'Pages in {snippet.locale.get_display_name()} that show "{snippet}" will fall back to another language once it is deleted.',
                )
    return None


@hooks.register("before_unpublish")
def protect_live_synced_blocks(request, instance):
    """Refuse to unpublish a synced block that live pages in its language show, since they would lose the block.

    Translated pages reference the default-locale snippet, so the pages are found through every translation.
    """
    if not isinstance(instance, SyncedBlockSnippet):
        return None

    pages_by_translation = get_pages_usage_for_snippets(get_synced_block_translations([instance]))
    page_ids = set().union(*pages_by_translation.values())
    # shortcut: ignores pages in locales that fall back to this one; count them too if FALLBACK_LOCALES grows.
    page_count = Page.objects.live().filter(pk__in=page_ids, locale_id=instance.locale_id).count()
    if not page_count:
        return None

    messages.error(
        request,
        f'"{instance}" is used on {page_count} published page{"" if page_count == 1 else "s"}. Remove it from those pages before unpublishing it.',
    )
    return redirect("wagtailsnippets_cms_syncedblocksnippet:list")


@hooks.register("register_admin_urls")
def register_workspace_admin_urls():
    return [
        path("workspaces/<slug:slug>/", WorkspaceView.as_view(), name="cms_workspace"),
    ]


@hooks.register("register_admin_menu_item")
def register_workspaces_menu():
    return SubmenuMenuItem(_("Workspaces"), workspaces_menu, name="workspaces", icon_name="grid", order=150)
