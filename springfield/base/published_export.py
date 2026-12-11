# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Rules for which rows of each model go into the public SQLite export."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core import serializers
from django.db import models

from wagtail.models import Revision


@dataclass
class ExportContext:
    """What the export rules share while one export runs."""


ExportRule = Callable[[ExportContext], Iterable[models.Model]]


def all_rows(model_label: str) -> ExportRule:
    """Build a rule that exports every row of the model, in primary key order."""

    def rows(context: ExportContext) -> Iterable[models.Model]:
        return apps.get_model(model_label)._base_manager.order_by("pk").iterator()

    return rows


EXPORT_RULES: dict[str, ExportRule] = {
    model_label: all_rows(model_label)
    for model_label in [
        "auth.Permission",
        "auth.Group",
        "product_details.ProductDetailsFile",
        "wagtailredirects.Redirect",
        "wagtaildocs.Document",
        "wagtailmedia.Media",
        "wagtailembeds.Embed",
        "wagtailimages.Image",
        "wagtailadmin.Admin",
        "wagtailcore.Site",
        "wagtailcore.Collection",
        "wagtailcore.GroupCollectionPermission",
        "wagtailcore.Page",
        "wagtailcore.GroupPagePermission",
        "wagtailcore.WorkflowPage",
        "wagtailcore.WorkflowContentType",
        "wagtailcore.WorkflowTask",
        "wagtailcore.Task",
        "wagtailcore.Workflow",
        "wagtailcore.GroupApprovalTask",
        "taggit.Tag",
        "taggit.TaggedItem",
        "waffle.Switch",
        "blog.BlogIndexPage",
        "blog.BlogArticlePage",
        "blog.BlogTopicPage",
        "blog.BlogTopic",
        "blog.BlogTag",
        "blog.TaggedBlogArticle",
        "blog.BlogAuthor",
        "blog.BlogArticleAuthor",
        "cms.StructuralPage",
        "cms.SimpleRichTextPage",
        "cms.FreeFormPage2026",
        "cms.SmartWindowPage",
        "cms.SmartWindowExplainerPage",
        "cms.WhatsNewIndexPage",
        "cms.WhatsNewPage2026",
        "cms.SpringfieldImage",
        "cms.ArticleIndexPage",
        "cms.ArticleDetailPage",
        "cms.ArticleThemePage",
        "cms.HomePage",
        "cms.DownloadPage",
        "cms.DownloadIndexPage",
        "cms.ThanksPage",
        "cms.RoadmapPage",
        "cms.ContactPage",
        "cms.ReferralHubPage",
        "cms.ReferralGetFirefoxPage",
        "cms.ShareFirefoxPage",
        "cms.FlareDocsIndexPage",
        "cms.BannerSnippet",
        "cms.PreFooterCTAFormSnippet",
        "cms.PreFooterCTASnippet",
        "cms.QRCodeFloatingSnippet",
        "cms.Tag",
        "cms.SetAsDefaultSnippet",
        "cms.PretranslatedPhrase",
        "cms.PencilBannerSnippet",
        "cms.QRCodeSnippet",
        "cms.ScrollToSeeMoreSnippet",
        "cms.SyncedBlockSnippet",
        "cms.NavigationSnippet",
        "cms.PartnerRepack",
        "cms.PencilBannerPlacement",
        "cms.HomePagePencilBannerPlacement",
        "cms.ArticleThemePagePencilBannerPlacement",
        "cms.ArticleDetailPagePencilBannerPlacement",
        "newsletter.Newsletter",
        "releasenotes.ProductRelease",
        "utils.GitRepoState",
        "sitemaps.SitemapURL",
    ]
}

# Models that are deliberately left out of the export, with the reason.
TRANSLATION_DATA_REASON = "Translation data may leak draft content"
UNREVIEWED_MODEL_REASON = "Not yet checked for unpublished or sensitive data, and not needed to seed a local database"
EXCLUDED_MODELS: dict[str, str] = {
    "auth.User": "PII",
    "wagtailcore.Revision": "Drafts may leak pre-published content, or stale/dead content",
    "sessions.Session": "Security risk",
    "contenttypes.ContentType": "Dumped separately",
    "wagtailcore.Locale": "Dumped separately",
    "wagtailusers.UserProfile": "PII",
    "wagtailimages.Rendition": "Renditions",
    "wagtailsearch.IndexEntry": "Wagtail search indices need rebuilding and search history is not important",
    "wagtailcore.ModelLogEntry": "May contain PII",
    "wagtailcore.CollectionViewRestriction": "May include passwords",
    "wagtailcore.UploadedFile": "Unavailable data in local builds",
    "wagtailcore.ReferenceIndex": "Can be rebuilt locally",
    "wagtailcore.PageViewRestriction": "May include passwords",
    "wagtailcore.TaskState": "Comment field may contain sensitive info",
    "wagtailcore.WorkflowState": "If included, causes integrity errors because it needs TaskState to be present, too",
    "wagtailcore.PageLogEntry": "May contain sensitive info",
    "wagtailcore.Comment": "May contain sensitive info",
    "wagtailcore.CommentReply": "May contain sensitive info",
    "wagtailcore.PageSubscription": "Dependent on User model",
    "admin.LogEntry": "Dependent on User model",
    "wagtaildraftsharing.WagtaildraftsharingLink": "Sensitive, linked to user, and irrelevant because the Revisions do not exist",
    "cms.RoutingRule": UNREVIEWED_MODEL_REASON,
    "cms.RoutingCondition": UNREVIEWED_MODEL_REASON,
    "cms.RoutingConfig": UNREVIEWED_MODEL_REASON,
    "wagtail_localize.LocaleSynchronization": TRANSLATION_DATA_REASON,
    "wagtail_localize.SegmentOverride": TRANSLATION_DATA_REASON,
    "wagtail_localize.Translation": TRANSLATION_DATA_REASON,
    "wagtail_localize.TemplateSegment": TRANSLATION_DATA_REASON,
    "wagtail_localize.TranslationContext": TRANSLATION_DATA_REASON,
    "wagtail_localize.RelatedObjectSegment": TRANSLATION_DATA_REASON,
    "wagtail_localize.TranslatableObject": TRANSLATION_DATA_REASON,
    "wagtail_localize.StringTranslation": TRANSLATION_DATA_REASON,
    "wagtail_localize.Template": TRANSLATION_DATA_REASON,
    "wagtail_localize.String": TRANSLATION_DATA_REASON,
    "wagtail_localize.TranslationLog": TRANSLATION_DATA_REASON,
    "wagtail_localize.OverridableSegment": TRANSLATION_DATA_REASON,
    "wagtail_localize.TranslationSource": TRANSLATION_DATA_REASON,
    "wagtail_localize.StringSegment": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.LandedTranslationTask": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.OrderItem": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.JobFile": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.Order": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.Project": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.JobTranslation": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.Job": TRANSLATION_DATA_REASON,
    "wagtail_localize_smartling.ProjectTargetLocale": TRANSLATION_DATA_REASON,
    "wagtail_localize_dashboard.TranslationProgress": TRANSLATION_DATA_REASON,
    "wagtail_localize_dashboard.SnippetTranslationProgress": TRANSLATION_DATA_REASON,
    "cms.SpringfieldLocale": "Proxy of wagtailcore.Locale, which is dumped separately",
    "cms.SpringfieldRendition": "Renditions",
    "wagtailsearch.SQLiteFTSIndexEntry": "Wagtail search indices need rebuilding",
    "wagtailcore.APIToken": "Credentials",
    "wagtailcore.GroupSitePermission": UNREVIEWED_MODEL_REASON,
    "wagtailadmin.EditingSession": "Admin editing sessions are transient and linked to users",
    "wagtailadmin.FormState": "Admin form state is transient and linked to users",
    "base.TranslatedPagePermission": "Has no table: it only owns permissions",
    "base.ConfigValue": UNREVIEWED_MODEL_REASON,
    "firefox.FirefoxReferralData": UNREVIEWED_MODEL_REASON,
    "waffle.Sample": UNREVIEWED_MODEL_REASON,
    "waffle.Flag": UNREVIEWED_MODEL_REASON,
    "django_rq.Dashboard": "Irrelevant to local use and not a real DB table: data lives in Redis",
}


def null_excluded_relations(obj: models.Model, context: ExportContext) -> None:
    """Set foreign keys to users and revisions to None, because neither is exported."""
    excluded_related_models = (get_user_model(), Revision)
    for field in obj._meta.concrete_fields:
        if field.is_relation and field.null and field.related_model in excluded_related_models:
            setattr(obj, field.attname, None)


def iter_export_objects(context: ExportContext) -> Iterator[models.Model]:
    """Yield the objects of every model with an export rule, models in dependency order."""
    rule_models = [apps.get_model(model_label) for model_label in EXPORT_RULES]
    for model in serializers.sort_dependencies([(None, rule_models)], allow_cycles=True):
        for obj in EXPORT_RULES[model._meta.label](context):
            null_excluded_relations(obj, context)
            yield obj
