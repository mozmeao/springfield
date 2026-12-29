# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""
Springfield's changes to wagtail-localize-dashboard's "Manage Translations" view:
- alias badges
- "Select all except aliases" checkbox
- "Send to Smartling" bulk action
- Smartling details in "Translated via" column
"""

import logging

from django.contrib import messages
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.functional import cached_property
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString
from django.utils.translation import gettext as _, gettext_lazy, ngettext

from wagtail import hooks
from wagtail.models import Page
from wagtail_localize.models import StringSegment, StringTranslation, Translation, TranslationSource
from wagtail_localize_dashboard.views.management import PageTranslationsManageView, TranslationBulkAction
from wagtail_localize_smartling.constants import TRANSLATED_STATUSES, UNSYNCED_OR_PENDING_STATUSES
from wagtail_localize_smartling.models import Job, JobFile, OrderItem
from wagtail_localize_smartling.settings import settings as smartling_settings
from wagtail_localize_smartling.utils import compute_content_hash

from springfield.cms.utils import get_locale_name_with_alias_badge, is_alias_locale

logger = logging.getLogger(__name__)


def has_unsynced_changes(source: TranslationSource) -> bool:
    """wagtail-localize-dashboard's condition for showing "Sync translated pages", for snippets too."""
    # Snippets have no latest_revision_created_at, and those without RevisionMixin no latest_revision.
    latest_revision = getattr(source.get_source_instance(), "latest_revision", None)
    return bool(latest_revision and latest_revision.created_at > source.last_updated_at and source.translations.filter(enabled=True).exists())


class SourceHashes(dict):
    """
    Content hashes of translation sources by pk, computed on first use: exporting PO is costly, so cache it in the dict.
    """

    def __missing__(self, source: TranslationSource) -> str:
        self[source] = compute_content_hash(source.export_po())
        return self[source]


class SpringfieldPageTranslationsManageView(PageTranslationsManageView):
    template_name = "wagtail_localize_dashboard/springfield_manage_translations.html"

    @cached_property
    def source_hashes(self) -> SourceHashes:
        return SourceHashes()

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        alias_flags = {is_alias_locale(row.target_locale) for row in context["object_list"] if isinstance(row, Translation)}
        context["show_select_all_except_aliases"] = alias_flags == {True, False}
        return context

    @staticmethod
    def get_locale_html(translation) -> SafeString:
        # The package's method, with the alias badge in place of its "(alias)" suffix.
        name = get_locale_name_with_alias_badge(translation.target_locale)
        page = translation.target_page
        if page is None:
            return format_html('<span id="translation_{}_title">{}</span>', translation.pk, name)
        edit_url = reverse("wagtailadmin_pages:edit", args=(page.pk,))
        if not isinstance(translation, Translation):
            # No checkbox to describe, and its pk could clash with a translation's.
            return format_html('<a href="{}">{}</a>', edit_url, name)
        return format_html('<a id="translation_{}_title" href="{}">{}</a>', translation.pk, edit_url, name)

    def get_translated_via(self, translation: Translation) -> str:
        jobs = list(Job.objects.filter(translations=translation).order_by("pk").only("pk", "status", "order_id").prefetch_related("files"))
        smartling_translated = any(job.status in TRANSLATED_STATUSES for job in jobs)
        in_progress = [job for job in jobs if job.status in UNSYNCED_OR_PENDING_STATUSES]
        outdated_job = None
        if jobs and not in_progress:
            # A job has one file, and so one hash, for each page it carries.
            sent_hashes = {job_file.translation_source_id: job_file.content_hash for job_file in jobs[-1].files.all()}
            sent_hash = sent_hashes.get(translation.source_id)
            if sent_hash and sent_hash != self.source_hashes[translation.source]:
                outdated_job = jobs[-1]

        # The package's query; only the label for strings with neither tool nor user differs.
        rows = (
            StringTranslation.objects.filter(
                # Match string and context together, as Translation.get_progress() does.
                Exists(
                    StringSegment.objects.filter(
                        source=translation.source,
                        string_id=OuterRef("translation_of_id"),
                        context_id=OuterRef("context_id"),
                    )
                ),
                locale_id=translation.target_locale_id,
                has_error=False,
            )
            .values("tool_name")
            .annotate(count=Count("pk"), manual=Count("pk", filter=Q(last_translated_by__isnull=False)))
        )
        no_tool_label = _("Smartling") if smartling_translated else _("Other tool")
        counts = {}
        for row in rows:
            if row["tool_name"]:
                counts[row["tool_name"]] = counts.get(row["tool_name"], 0) + row["count"]
                continue
            for label, count in ((_("Manual"), row["manual"]), (no_tool_label, row["count"] - row["manual"])):
                if count:
                    counts[label] = counts.get(label, 0) + count

        job_links = [(job, _("Smartling: %(status)s") % {"status": job.get_status_display()}) for job in in_progress]
        if outdated_job:
            job_links = [(outdated_job, _("Source changed since last sent to Smartling"))]
        # The jobs URLs take an Order pk, and a job can be without an order.
        order_links = [(reverse("wagtail_localize_smartling_jobs:inspect", args=[job.order_id]), text) for job, text in job_links if job.order_id]
        # "Send to Smartling" refuses a translation in an unsubmitted order, which has no job to list it by.
        draft_orders = (
            OrderItem.objects.filter(
                order__submitted_at__isnull=True,
                translation_source=translation.source,
                translations=translation,
            )
            .order_by("order_id")
            .values_list("order_id", "order__name")
        )
        # The edit screen is where the order can be submitted, or the page removed from it.
        order_links += [
            (
                reverse("wagtail_localize_smartling_jobs:edit", args=[order_id]),
                _("Smartling: Waiting in unsubmitted order '%(order_name)s'") % {"order_name": order_name},
            )
            for order_id, order_name in draft_orders
        ]

        if not counts and not order_links:
            return _("Not translated yet")
        return format_html(
            "{}{}",
            format_html("<ul>{}</ul>", format_html_join("", "<li>{} ({})</li>", sorted(counts.items()))) if counts else "",
            format_html_join("", '<div><a href="{}">{}</a></div>', order_links),
        )


class SendToSmartlingBulkAction(TranslationBulkAction):
    display_name = gettext_lazy("Send to Smartling")
    action_type = "send_to_smartling"
    aria_label = gettext_lazy("Send selected translations to Smartling")
    action_priority = 35
    action_button_text = gettext_lazy("Yes, send to Smartling")
    no_action_button_text = gettext_lazy("No, don't send")
    no_access_text = gettext_lazy("You don't have permission to send these to Smartling:")
    ineligible_text = gettext_lazy(
        "These translations aren't translated in Smartling, aren't syncing, or are already waiting in a Smartling job or order:"
    )
    template_name = "wagtail_localize_dashboard/springfield_confirm_send_to_smartling.html"

    @cached_property
    def source_hashes(self) -> SourceHashes:
        return SourceHashes()

    def get_all_objects_in_listing_query(self, parent_id: str | None) -> list:
        # `?id=all` would otherwise mean every Translation on the site; the manage view never offers it.
        return []

    def is_eligible(self, translation: Translation) -> bool:
        if translation.target_locale.language_code in smartling_settings.EXCLUDE_LOCALES or not translation.enabled:
            return False
        if OrderItem.objects.filter(
            order__submitted_at__isnull=True,
            translation_source=translation.source,
            translations=translation,
        ).exists():
            # Waiting in an order nobody has submitted: it leaves for Smartling with that order.
            return False
        own_file_was_never_sent = JobFile.objects.filter(job=OuterRef("pk"), translation_source=translation.source, file_uri="")
        # Unlike the library, count a job that also carries other pages: this page is already queued for Smartling.
        return not (
            Job.objects.filter(
                # Project.get_current() calls Smartling, which would break the confirmation page during an outage.
                project__environment=smartling_settings.ENVIRONMENT,
                project__project_id=smartling_settings.PROJECT_ID,
                translations=translation,
                files__translation_source=translation.source,
                files__content_hash=self.source_hashes[translation.source],
                status__in=UNSYNCED_OR_PENDING_STATUSES,
            )
            # A blocked job cannot deliver this page if Smartling never took its file, so the library sends a new one.
            .exclude(Q(sync_blocked=True) & (Q(translation_job_uid="") | Q(Exists(own_file_was_never_sent))))
            .exists()
        )

    def has_perm(self, translation: Translation) -> bool:
        # wagtail-localize's submit views' checks: the permission, and edit rights on the source.
        user = self.request.user
        if not user.has_perm("wagtail_localize.submit_translation"):
            return False
        instance = translation.source.get_source_instance()
        if isinstance(instance, Page):
            return instance.permissions_for_user(user).can_edit()
        return type(instance).snippet_viewset.permission_policy.user_has_permission_for_instance(user, "change", instance)

    def get_confirm_text(self, count: int) -> str:
        return ngettext(
            "A Smartling job will be created for the selected locale.",
            "A Smartling job will be created for the selected locales.",
            count,
        )

    def get_context_data(self, **kwargs) -> dict:
        context = super().get_context_data(**kwargs)
        sources = {item["item"].source for item in context["items"]}
        context["source_behind"] = any(has_unsynced_changes(source) for source in sources)
        return context

    @classmethod
    def execute_action(cls, objects: list[Translation], user=None, **kwargs) -> None:
        # One at a time: adding several locales to a synced job rolls them all back if one fails, even those
        # Smartling accepted. Later calls for a source add to the job the first one created.
        # shortcut: each call exports the source's PO again, fine for a page's handful of locales.
        for translation in objects:
            Job.get_or_create_from_source_and_translation_data(translation.source, [translation], user=user, due_date=None)

    def run_hooks(self, hook_name: str, objects: list[Translation]) -> HttpResponse | None:
        """
        Run Wagtail's `hook_name` bulk action hooks, as BulkAction does.

        A hook stops the action by returning an HTTP response (anything with a `status_code`). The first
        response is returned to be sent by the view; None means every hook let the action go on.
        """
        for hook in hooks.get_hooks(hook_name):
            result = hook(self.request, self.action_type, objects, self)
            if hasattr(result, "status_code"):
                return result
        return None

    def form_valid(self, form) -> HttpResponse:
        # Not Wagtail's form_valid: its transaction would roll back locales Smartling has already
        # added to a synced job. The package commits each of those as Smartling accepts it.
        objects, _context = self.get_actionable_objects()
        if response := self.run_hooks("before_bulk_action", objects):
            return response
        try:
            self.execute_action(objects, **self.get_execution_context())
        except Exception:
            # Broad on purpose: Smartling connection and API errors, or anything else mid-creation.
            logger.exception("Creating a Smartling job from the manage translations view failed")
            # Sent translations are now in a pending job for their content, so no longer eligible.
            sent = sum(not self.is_eligible(translation) for translation in objects)
            if sent:
                text = ngettext(
                    "We couldn't send all the selected translations to Smartling: %(count)d was sent. Please try the rest again later.",
                    "We couldn't send all the selected translations to Smartling: %(count)d were sent. Please try the rest again later.",
                    sent,
                ) % {"count": sent}
            else:
                text = _("We couldn't create the Smartling job, so nothing was sent. Please try again later.")
            messages.error(self.request, text)
        else:
            if response := self.run_hooks("after_bulk_action", objects):
                return response
            if objects:
                messages.success(self.request, self.get_success_text(len(objects)))
        return redirect(self.next_url)

    def get_success_text(self, count: int) -> str:
        return ngettext("%(count)d translation sent to Smartling", "%(count)d translations sent to Smartling", count) % {"count": count}
