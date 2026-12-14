# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Rules for which rows of each model go into the public SQLite export."""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from itertools import chain

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core import serializers
from django.core.management.base import CommandError
from django.db import models

from taggit.models import TaggedItem
from wagtail.fields import StreamField
from wagtail.models import DraftStateMixin, Page, PageViewRestriction, ReferenceIndex, Revision, Site

FILE_MODELS: tuple[str, ...] = ("cms.SpringfieldImage", "wagtailimages.Image", "wagtaildocs.Document", "wagtailmedia.Media")


@dataclass
class ExportContext:
    """What the export rules share while one export runs."""

    # Live pages that are not under a view restriction.
    exported_page_ids: set[int] = field(default_factory=set)
    # Unrestricted, non-live ancestors of exported pages, kept so their descendants' URLs resolve.
    stub_page_ids: set[int] = field(default_factory=set)
    restricted_page_count: int = 0
    # Live snippets, plus snippets that an exported or stub page requires.
    exported_snippet_ids: dict[type[models.Model], set[int]] = field(default_factory=dict)
    # Non-live snippets that are exported only because a stub page requires them.
    unpublished_snippet_ids_kept_for_stubs: dict[type[models.Model], set[int]] = field(default_factory=dict)
    # Tags used by an exported taggit.TaggedItem row.
    exported_tag_ids: set[int] = field(default_factory=set)
    # IDs of the objects that exported pages, stub pages and exported snippets refer to, by base content type ID.
    referenced_object_ids: dict[int, set[str]] = field(default_factory=dict)
    # "<label>.<field>" once for each stub page whose field kept its value.
    stub_fields_kept: list[str] = field(default_factory=list)


def build_export_context() -> ExportContext:
    """Work out which pages, snippets, files and tags are exported, and which pages are kept as stubs."""
    restricted_paths = tuple(PageViewRestriction.objects.values_list("page__path", flat=True))
    exported_paths = set()
    context = ExportContext()
    non_live_pages = {}
    for page_id, path, live in Page.objects.values_list("id", "path", "live"):
        if path.startswith(restricted_paths):
            context.restricted_page_count += 1
        elif live:
            context.exported_page_ids.add(page_id)
            exported_paths.add(path)
        else:
            non_live_pages[path] = page_id
    ancestor_paths = {path[: Page.steplen * depth] for path in exported_paths for depth in range(1, len(path) // Page.steplen)}
    context.stub_page_ids = {page_id for path, page_id in non_live_pages.items() if path in ancestor_paths}

    rule_models = [apps.get_model(model_label) for model_label in EXPORT_RULES]
    for model in rule_models:
        if issubclass(model, DraftStateMixin) and not issubclass(model, Page):
            context.exported_snippet_ids[model] = set(model._base_manager.filter(live=True).values_list("pk", flat=True))
    # Stubs keep their required fields, so the snippets those point at are needed too.
    snippet_ids_required_by_stubs = defaultdict(set)
    for page_model in rule_models:
        if not issubclass(page_model, Page):
            continue
        for page_field in page_model._meta.local_fields:
            if page_field.is_relation and not page_field.null and page_field.related_model in context.exported_snippet_ids:
                required_snippet_ids = page_model._base_manager.values_list(page_field.attname, flat=True)
                context.exported_snippet_ids[page_field.related_model].update(required_snippet_ids.filter(pk__in=context.exported_page_ids))
                snippet_ids_required_by_stubs[page_field.related_model].update(required_snippet_ids.filter(pk__in=context.stub_page_ids))
    for snippet_model, snippet_ids in snippet_ids_required_by_stubs.items():
        context.unpublished_snippet_ids_kept_for_stubs[snippet_model] = snippet_ids - context.exported_snippet_ids[snippet_model]
        context.exported_snippet_ids[snippet_model].update(snippet_ids)

    context.referenced_object_ids = collect_references(context)
    for content_type_id, object_id, tag_id in TaggedItem.objects.values_list("content_type_id", "object_id", "tag_id"):
        if is_tagged_object_exported(content_type_id, object_id, context):
            context.exported_tag_ids.add(tag_id)
    return context


def collect_references(context: ExportContext) -> dict[int, set[str]]:
    """Find the IDs of the objects that exported pages, stub pages and exported snippets refer to, by base content type ID."""
    referenced_object_ids = defaultdict(set)
    pages = Page.objects.filter(pk__in=context.exported_page_ids | context.stub_page_ids).specific().iterator()
    snippets = (
        obj for model, snippet_ids in context.exported_snippet_ids.items() for obj in model._base_manager.filter(pk__in=snippet_ids).iterator()
    )
    for obj in chain(pages, snippets):
        if isinstance(obj, Page) and obj.pk in context.stub_page_ids:
            clear_stub_content(obj)
        for content_type_id, object_id, _model_path, _content_path in ReferenceIndex._extract_references_from_object(obj):
            referenced_object_ids[content_type_id].add(object_id)
    return referenced_object_ids


def get_referenced_ids(model: type[models.Model], context: ExportContext) -> set[str]:
    """The primary keys, as strings, of the rows of `model` that exported content refers to."""
    return context.referenced_object_ids.get(ReferenceIndex._get_base_content_type(model).id, set())


def is_tagged_object_exported(content_type_id: int, object_id: int, context: ExportContext) -> bool:
    """Whether the object a taggit.TaggedItem row tags is exported; False when its model no longer exists."""
    model = ContentType.objects.get_for_id(content_type_id).model_class()
    return model is not None and is_exported(model, object_id, context)


def is_exported(model: type[models.Model], pk: int | str, context: ExportContext) -> bool:
    """Whether the row of `model` with this primary key goes into the export."""
    if issubclass(model, Page):
        return pk in context.exported_page_ids
    if issubclass(model, DraftStateMixin):
        return pk in context.exported_snippet_ids.get(model, set())
    if model._meta.label in FILE_MODELS:
        return str(pk) in get_referenced_ids(model, context)
    return True


ExportRule = Callable[[ExportContext], Iterable[models.Model]]


def all_rows(model_label: str) -> ExportRule:
    """Build a rule that exports every row of the model, in primary key order."""

    def rows(context: ExportContext) -> Iterable[models.Model]:
        return apps.get_model(model_label)._base_manager.order_by("pk").iterator()

    return rows


def page_rows(context: ExportContext) -> Iterator[Page]:
    """Export the base rows of exported and stub pages, with their drafts and stub SEO text dropped."""
    pages = Page.objects.filter(pk__in=context.exported_page_ids | context.stub_page_ids)
    child_counts = Counter(path[: -Page.steplen] for path in pages.values_list("path", flat=True))
    for page in pages.order_by("pk").iterator():
        page.numchild = child_counts[page.path]
        page.draft_title = page.title
        page.has_unpublished_changes = False
        if page.pk in context.stub_page_ids:
            page.seo_title = ""
            page.search_description = ""
        yield page


def clear_stub_content(page: Page) -> list[str]:
    """Empty the fields a page model adds to Page, returning "<label>.<field>" for each one that must keep a value."""
    kept_fields = []
    for page_field in type(page)._meta.local_fields:
        if page_field.name == "page_ptr":
            continue
        if isinstance(page_field, StreamField):
            setattr(page, page_field.attname, [])
        elif isinstance(page_field, (models.TextField, models.CharField)) and page_field.blank:
            setattr(page, page_field.attname, "")
        elif page_field.is_relation and page_field.null:
            setattr(page, page_field.attname, None)
        else:
            kept_fields.append(f"{page._meta.label}.{page_field.name}")
    return kept_fields


def page_subclass_rows(model_label: str) -> ExportRule:
    """Build a rule that exports a page model's rows for exported and stub pages, with stub content cleared."""

    def rows(context: ExportContext) -> Iterator[Page]:
        model = apps.get_model(model_label)
        pages = model.objects.filter(pk__in=context.exported_page_ids | context.stub_page_ids)
        for page in pages.order_by("pk").iterator():
            if page.pk in context.stub_page_ids:
                context.stub_fields_kept.extend(clear_stub_content(page))
            yield page

    return rows


def snippet_rows(model_label: str) -> ExportRule:
    """Build a rule that exports a snippet model's exported rows, in primary key order."""

    def rows(context: ExportContext) -> Iterable[models.Model]:
        model = apps.get_model(model_label)
        return model._base_manager.filter(pk__in=context.exported_snippet_ids[model]).order_by("pk").iterator()

    return rows


def linked_rows(model_label: str, *relation_names: str) -> ExportRule:
    """Build a rule that exports the rows whose named relations all point at exported rows or are empty."""

    def rows(context: ExportContext) -> Iterator[models.Model]:
        model = apps.get_model(model_label)
        relation_fields = [model._meta.get_field(relation_name) for relation_name in relation_names]
        for obj in model._base_manager.order_by("pk").iterator():
            related_keys = [(relation_field.related_model, getattr(obj, relation_field.attname)) for relation_field in relation_fields]
            if all(related_pk is None or is_exported(related_model, related_pk, context) for related_model, related_pk in related_keys):
                yield obj

    return rows


def file_rows(model_label: str) -> ExportRule:
    """Build a rule that exports the rows of a file model that exported content refers to, in primary key order."""

    def rows(context: ExportContext) -> Iterable[models.Model]:
        model = apps.get_model(model_label)
        return model._base_manager.filter(pk__in=get_referenced_ids(model, context)).order_by("pk").iterator()

    return rows


def tagged_item_rows(context: ExportContext) -> Iterator[TaggedItem]:
    """Export the taggit.TaggedItem rows whose tagged object is exported."""
    for tagged_item in TaggedItem.objects.order_by("pk").iterator():
        if is_tagged_object_exported(tagged_item.content_type_id, tagged_item.object_id, context):
            yield tagged_item


def tag_rows(context: ExportContext) -> Iterable[models.Model]:
    """Export the taggit.Tag rows used by an exported taggit.TaggedItem row."""
    return apps.get_model("taggit.Tag").objects.filter(pk__in=context.exported_tag_ids).order_by("pk").iterator()


def site_rows(context: ExportContext) -> Iterator[Site]:
    """Export every Site, failing if a site's root page is neither exported nor a stub."""
    for site in Site.objects.order_by("pk").iterator():
        if site.root_page_id not in context.exported_page_ids | context.stub_page_ids:
            raise CommandError(f"The root page {site.root_page_id} of site {site} is not exported.")
        yield site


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

EXPORT_RULES["wagtailcore.Page"] = page_rows
for model_label in EXPORT_RULES:
    model = apps.get_model(model_label)
    if issubclass(model, Page) and model is not Page:
        EXPORT_RULES[model_label] = page_subclass_rows(model_label)
    elif issubclass(model, DraftStateMixin) and not issubclass(model, Page):
        EXPORT_RULES[model_label] = snippet_rows(model_label)
EXPORT_RULES.update(
    {
        "wagtailredirects.Redirect": linked_rows("wagtailredirects.Redirect", "redirect_page"),
        "wagtailcore.GroupPagePermission": linked_rows("wagtailcore.GroupPagePermission", "page"),
        "wagtailcore.WorkflowPage": linked_rows("wagtailcore.WorkflowPage", "page"),
        "cms.PencilBannerPlacement": linked_rows("cms.PencilBannerPlacement", "page", "snippet"),
        "cms.HomePagePencilBannerPlacement": linked_rows("cms.HomePagePencilBannerPlacement", "page", "snippet"),
        "cms.ArticleThemePagePencilBannerPlacement": linked_rows("cms.ArticleThemePagePencilBannerPlacement", "page", "snippet"),
        "cms.ArticleDetailPagePencilBannerPlacement": linked_rows("cms.ArticleDetailPagePencilBannerPlacement", "page", "snippet"),
        "blog.TaggedBlogArticle": linked_rows("blog.TaggedBlogArticle", "content_object", "tag"),
        "blog.BlogArticleAuthor": linked_rows("blog.BlogArticleAuthor", "page", "author"),
        "taggit.TaggedItem": tagged_item_rows,
        "taggit.Tag": tag_rows,
        "wagtailcore.Site": site_rows,
    }
)
EXPORT_RULES.update({model_label: file_rows(model_label) for model_label in FILE_MODELS})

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
    """Set nullable foreign keys to None when they point at users, revisions, or pages or snippets that are not exported."""
    excluded_related_models = (get_user_model(), Revision)
    for relation_field in obj._meta.concrete_fields:
        if not (relation_field.is_relation and relation_field.null):
            continue
        if relation_field.related_model in excluded_related_models or not is_exported(
            relation_field.related_model, getattr(obj, relation_field.attname), context
        ):
            setattr(obj, relation_field.attname, None)


def iter_export_objects(context: ExportContext) -> Iterator[models.Model]:
    """Yield the objects of every model with an export rule, models in dependency order."""
    rule_models = [apps.get_model(model_label) for model_label in EXPORT_RULES]
    for model in serializers.sort_dependencies([(None, rule_models)], allow_cycles=True):
        for obj in EXPORT_RULES[model._meta.label](context):
            null_excluded_relations(obj, context)
            yield obj
