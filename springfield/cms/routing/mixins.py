# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The routing adoption mixin.

``RoutingMixin`` is the whole adoption surface a consumer page type touches. It
declares exactly two overridable hooks — a **trigger** and an **eligibility predicate**
— adapts the serve path onto them, and wires a "User Routing" edit tab holding the
rules and kill-switch panels. The tab's condition signals are narrowed from the trigger
itself, so nothing extra is declared for that. It adds **no database fields** (all state
lives in the routing tables keyed to ``wagtailcore.Page``), so adopting it produces **no
migration**.
"""

from contextlib import contextmanager

from django.conf import settings
from django.db import models
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

import waffle
from wagtail.admin.forms import WagtailAdminPageForm
from wagtail.admin.panels import HelpPanel, InlinePanel, MultiFieldPanel, ObjectList, TabbedInterface
from wagtail.utils.decorators import cached_classmethod

from springfield.cms.routing.dispatch import SERVE_PREVIEW, SERVE_REDIRECT, SERVE_RESOLVER, USER_ROUTING_SWITCH, decide_routing
from springfield.cms.routing.models import RoutingConfig, localized_target, rule_panels
from springfield.cms.routing.params import LOOP_BREAKER_PARAM
from springfield.cms.routing.preview import get_preview_response, is_preview_admin, is_preview_request
from springfield.cms.routing.resolver import render_resolver, usable_rules
from springfield.cms.routing.server_match import (
    CDN_CACHEABLE_SERVER_SIGNALS,
    get_allowed_server_signals,
    matched_target,
    redirect_to_target,
)
from springfield.cms.routing.signals import registry

# Consumer-agnostic guidance shown at the top of the "User Routing" tab. Kept
# generic (no per-consumer specifics) and localized; HTML is allowed in a HelpPanel.
ROUTING_TAB_HELP = _(
    "<p>Rules are checked <strong>top to bottom, first match wins</strong> — drag to reorder. "
    "A visitor is routed to the first rule whose conditions all match; if none match, they stay "
    "on this page.</p>"
    "<p>Each rule needs at least one condition, or “Match all triggered visitors” to route everyone. "
    "The <strong>kill switch</strong> in Options pauses routing without deleting any rules — "
    "it takes effect when you <strong>publish</strong>, like every other change on this page, "
    "and reaches already-cached pages shortly after.</p>"
)


# Shown instead of ROUTING_TAB_HELP on pages that match their rules on the server. The
# last sentence is filled in per surface, since how soon a pause reaches visitors depends
# on whether that surface's responses are cached.
ORGANIC_ROUTING_TAB_HELP = _(
    "<p>This page checks its rules <strong>on the server</strong>, for every visitor. A visitor who "
    "matches is redirected to the rule's target; everyone else, search engines included, sees this "
    "page unchanged.</p>"
    "<p>Rules are checked <strong>top to bottom, first match wins</strong>. Drag to reorder. Each rule "
    "needs at least one condition, and only signals the server knows are offered.</p>"
    "<p>Countries use two-letter ISO codes. Mainland China is CN; Hong Kong (HK), Macao (MO) and "
    "Taiwan (TW) have their own codes.</p>"
    "<p>The <strong>kill switch</strong> in Options pauses routing without deleting any rules. It takes "
    "effect when you <strong>publish</strong>, {pause_reaches_visitors}.</p>"
)


def get_organic_routing_tab_help(responses_are_cached):
    """``ORGANIC_ROUTING_TAB_HELP`` with the kill-switch line this surface's caching calls for."""
    pause_reaches_visitors = (
        format_lazy(_("and reaches cached pages within {minutes} minutes"), minutes=settings.ROUTING_RESOLVER_CACHE_SECONDS // 60)
        if responses_are_cached
        else _("and the next visitor sees it, because nothing on this page is cached")
    )
    return format_lazy(ORGANIC_ROUTING_TAB_HELP, pause_reaches_visitors=pause_reaches_visitors)


# Save errors on pages that match their rules on the server.
MATCH_ALL_ON_SERVER_ERROR = _("Match all would send every visitor, including search engines, to the target. Add a condition, or use a redirect.")
BROWSER_SIGNAL_ON_SERVER_ERROR = _("This page checks its rules on the server, which can't read “%(name)s”. Pick a signal from the list.")
NO_CONDITION_ON_SERVER_ERROR = _("Add at least one condition.")


class RoutingPageForm(WagtailAdminPageForm):
    """Page form owning admin-side routing validation: the condition floor, target/signal
    scope guards, hidden-formset scoping on non-canonical instances, and kill-switch
    auto-create — see each method for why it can't live on the model or a panel."""

    # Formsets owned by the routing tab (hidden on non-canonical instances).
    ROUTING_FORMSETS = ("routing_rules", "routing_config")

    def __init__(self, *args, **kwargs):
        # Ensure a canonical page always shows its kill-switch checkbox with no "Add" step.
        # Add an (unsaved) RoutingConfig to the instance's in-memory cluster BEFORE
        # the formsets are built, so the checkbox renders on the very first load and the
        # record is persisted only when the page is saved. Done here rather than via a
        # panel ``min_num`` (an unchanged empty form can't satisfy ``validate_min``) and via
        # the cluster rather than a DB write (which a same-request formset can miss).
        instance = kwargs.get("instance")
        if instance is not None and getattr(instance, "pk", None):
            predicate = getattr(instance, "is_routing_canonical", None)
            if callable(predicate) and predicate() and not instance.routing_config.all():
                instance.routing_config.add(RoutingConfig())
        super().__init__(*args, **kwargs)

    def _is_routing_canonical(self):
        predicate = getattr(self.instance, "is_routing_canonical", None)
        return bool(callable(predicate) and predicate())

    @contextmanager
    def _routing_formsets_scoped(self):
        """Temporarily drop the routing formsets on non-canonical instances."""
        if self._is_routing_canonical():
            yield
            return
        original = self.formsets
        self.formsets = {name: formset for name, formset in original.items() if name not in self.ROUTING_FORMSETS}
        try:
            yield
        finally:
            self.formsets = original

    def is_valid(self):
        with self._routing_formsets_scoped():
            return super().is_valid()

    def save(self, commit=True):
        with self._routing_formsets_scoped():
            return super().save(commit=commit)

    def clean(self):
        cleaned_data = super().clean()
        # On non-canonical instances the routing formsets are scoped out (above), so this
        # is a no-op there; on canonical instances it enforces the condition-floor.
        rules_formset = self.formsets.get("routing_rules")
        if rules_formset is not None:
            # Force nested validation now: ClusterForm validates child formsets only
            # after this form's clean() runs, so the conditions aren't populated yet.
            rules_formset.is_valid()
            for rule_form in rules_formset.forms:
                self._enforce_condition_floor(rule_form)
                self._enforce_target_scope(rule_form)
                self._enforce_signal_scope(rule_form)
                self._enforce_server_signals(rule_form)
        return cleaned_data

    def _enforce_signal_scope(self, rule_form):
        # A condition on the surface's own arming param can never be useful: the
        # resolver only runs once that param already holds its arming value, so the
        # condition is always true (or, for any other value, always false). The narrowed
        # dropdown keeps authors away from it; this makes it an actual rejection rather
        # than a hidden <option>, and also covers the ORM/API path into the admin.
        param = type(self.instance).get_routing_arming_param()
        if not param:
            return
        conditions_formset = rule_form.formsets.get("conditions")
        if conditions_formset is None:
            return
        for condition_form in conditions_formset.forms:
            data = getattr(condition_form, "cleaned_data", None)
            if not data or data.get("DELETE") or data.get("signal") != param:
                continue
            condition_form.add_error(
                "signal",
                _("“%(name)s” is what triggers routing on this page, so a condition on it always matches.") % {"name": param},
            )

    def _matches_on_server(self):
        return type(self.instance).routing_matches_on_server()

    def _enforce_condition_floor(self, rule_form):
        data = getattr(rule_form, "cleaned_data", None)
        # Skip blank extra rows and rows marked for deletion.
        if not data or data.get("DELETE"):
            return
        if data.get("match_all"):
            # On the server, match all would redirect every visitor, crawlers included.
            if self._matches_on_server():
                rule_form.add_error("match_all", MATCH_ALL_ON_SERVER_ERROR)
            return
        if not any(self._live_condition_forms(rule_form)):
            if self._matches_on_server():
                rule_form.add_error("match_all", NO_CONDITION_ON_SERVER_ERROR)
            else:
                rule_form.add_error("match_all", _("Add at least one condition, or enable “Match all triggered visitors”."))

    def _enforce_server_signals(self, rule_form):
        # The narrowed dropdown is presentation only; this also covers a hand-crafted POST.
        if not self._matches_on_server():
            return
        data = getattr(rule_form, "cleaned_data", None)
        if not data or data.get("DELETE"):
            return
        allowed = get_allowed_server_signals(type(self.instance))
        for condition_form in self._live_condition_forms(rule_form):
            signal = condition_form.cleaned_data.get("signal")
            if signal and signal not in allowed:
                condition_form.add_error("signal", BROWSER_SIGNAL_ON_SERVER_ERROR % {"name": signal})

    @staticmethod
    def _live_condition_forms(rule_form):
        conditions_formset = rule_form.formsets.get("conditions")
        condition_forms = conditions_formset.forms if conditions_formset is not None else []
        return [form for form in condition_forms if getattr(form, "cleaned_data", None) and not form.cleaned_data.get("DELETE")]

    def _enforce_target_scope(self, rule_form):
        # Admin-side counterpart of RoutingRule.clean()'s target guards. A rule the author is
        # *adding* has no ``page`` set when the model cleans (modelcluster attaches it on
        # save), so the model guards cannot see the hosting page for new rules — they do run
        # for a rule that already exists, and for the ORM path. Enforcing them here catches a
        # bad target inline however the rule arrived (the type-scoped chooser narrows the
        # choices; this guarantees correctness).
        data = getattr(rule_form, "cleaned_data", None)
        if not data or data.get("DELETE"):
            return
        if data.get("target") is None:
            return
        # Resolve into this page's locale first, so the guards judge the page a visitor here
        # would actually be sent to.
        target = localized_target(data.get("target"), self.instance)
        if target is None:
            # The chosen page exists only in another language. Two very different situations
            # produce this, and only one is a mistake:
            #
            # * a rule copied here when the page was translated still stores the source
            #   locale's target. The author never chose it and may not even have opened the
            #   routing tab; the rule stays inert until the target is translated, then starts
            #   working on its own. Erroring would block saves for unrelated edits.
            # * the author just picked this page. It can never route anyone from here, so
            #   telling them now is the whole point — after saving, nothing would ever say so.
            #
            # An untouched page chooser does not appear in ``changed_data``, and Django's
            # ModelChoiceField compares initial and submitted values as strings, so the stored
            # id coming back as "5" against an initial 5 is correctly read as unchanged.
            if "target" in rule_form.changed_data:
                rule_form.add_error("target", _("That page has no version in this page's language, so this rule could never fire."))
            return
        # A resolved target is in this page's language by construction, so the self-target and
        # descendant checks below are the only ones that can still apply.
        if target.pk == self.instance.pk:
            rule_form.add_error("target", _("A rule cannot target its own page."))
        elif not target.is_descendant_of(self.instance):
            rule_form.add_error("target", _("The target page must be a descendant of the page this rule is attached to."))


def routing_tab_is_shown(instance):
    """Whether the "User Routing" tab should render for ``instance``.

    The tab is shown only on canonical instances: a routing-enabled page
    *type* can have non-canonical instances (e.g. a variant nested under a canonical)
    whose rules would never fire at dispatch, so presenting a fully-functional-looking
    routing tab there would be dead config. Evaluated from the page's own eligibility
    predicate, which reads its tree position.
    """
    predicate = getattr(instance, "is_routing_canonical", None)
    return bool(instance is not None and callable(predicate) and predicate())


class RoutingObjectList(ObjectList):
    """An edit-tab that renders only on canonical instances."""

    class BoundPanel(ObjectList.BoundPanel):
        def is_shown(self):
            return routing_tab_is_shown(self.instance)


class RoutingMixin(models.Model):
    """Abstract mixin a Wagtail page type mixes in to adopt routing.

    A consumer declares exactly two things by overriding the hooks below and adds
    no view code, no framework code, and no schema. List this mixin **before** the
    page base class so its ``get_edit_handler`` wins in the MRO.
    """

    class Meta:
        abstract = True

    # -- Adoption surface: the only two things a consumer declares --

    @classmethod
    def get_routing_trigger(cls):
        """This surface's trigger — the arming condition under which routing fires.

        Default **unset** (``None``): absent a trigger, dispatch never fires and
        organic traffic is untouched. A consumer overrides this to return its arming
        condition.
        """
        return None

    def is_routing_canonical(self):
        """Whether this page may *host* rules — the consumer's notion of "canonical".

        Framework default is **fail-closed** (``False``): a half-adopted
        consumer never routes and never shows the routing tab. Each consumer overrides
        this with a predicate over its own tree.
        """
        return False

    @classmethod
    def get_routing_arming_param(cls):
        """The query param this surface arms on, if it is also a registry signal.

        Derived from the trigger rather than declared separately, so it can never drift
        from what actually arms the surface. Returns ``None`` for a surface with no
        trigger, a non-param trigger, or a param that isn't a signal -- in every case
        there is nothing to withhold.
        """
        if cls._meta.abstract:
            return None
        trigger = cls.get_routing_trigger()
        param = getattr(trigger, "param_name", None)
        return param if param in registry else None

    @classmethod
    def routing_matches_on_server(cls):
        """Whether this surface's rules are matched on the server rather than in the browser."""
        return bool(getattr(cls.get_routing_trigger(), "matches_on_server", False))

    @classmethod
    def get_routing_server_signals(cls):
        """The signals this surface may match on the server.

        Defaults to the signals the CDN cache key carries, since a cached response can only
        reach visitors it was decided for. A surface whose responses are never cached
        overrides this to widen the set.
        """
        return CDN_CACHEABLE_SERVER_SIGNALS

    # -- Admin wiring: the framework-owned "User Routing" tab --

    # The condition-floor validation lives on the page form, not the rule
    # model, because modelcluster only attaches nested conditions at save time — see
    # RoutingPageForm. Consumers inherit this; one with its own base_form_class should
    # subclass RoutingPageForm to keep the floor.
    base_form_class = RoutingPageForm

    # Page type(s) a rule's target chooser is scoped to. ``None`` = any page; a
    # consumer sets this to its own type(s) — model class(es) or "app.Model" string(s) —
    # so authors aren't offered unrelated pages. Correctness is still enforced by the
    # descendant/self-target guards, so this is a usability narrowing, not the guard.
    routing_target_page_types = None

    @classmethod
    def get_routing_tab(cls):
        """The "User Routing" tab: guidance, page-level options, then the rules."""
        on_server = cls.routing_matches_on_server()
        server_signals = get_allowed_server_signals(cls) if on_server else None
        panels = [
            # Consumer-agnostic guidance on how matching works. Only an uncached surface
            # widens its signal set, so the set it declares also says whether a pause
            # reaches visitors at once.
            HelpPanel(
                content=get_organic_routing_tab_help(server_signals == CDN_CACHEABLE_SERVER_SIGNALS) if on_server else ROUTING_TAB_HELP,
            ),
            # Page-level routing options, grouped so future per-page settings nest here.
            # For now it holds the kill switch (0-or-1 per page); its pause checkbox always
            # renders with no "Add" step because RoutingPageForm auto-adds the record
            # for canonical pages — not via min_num, which would block saving a page with no
            # record yet.
            MultiFieldPanel(
                [InlinePanel("routing_config", label=_("Kill switch"), max_num=1)],
                heading=_("Options"),
            ),
            # Rules, with the target chooser scoped to the consumer's page type(s) and
            # the condition signals narrowed by the consumer's own trigger.
            InlinePanel(
                "routing_rules",
                panels=rule_panels(
                    cls.routing_target_page_types,
                    cls.get_routing_arming_param(),
                    server_signals=server_signals,
                ),
                label=_("Rules"),
            ),
        ]
        return RoutingObjectList(panels, heading=_("User Routing"))

    @cached_classmethod
    def get_edit_handler(cls):
        """Extend Wagtail's default page tabs with the "User Routing" tab.

        Mirrors Wagtail's default ``TabbedInterface`` (Content / Promote / Settings)
        and appends the routing tab. A consumer that defines its own ``edit_handler``
        is left untouched (it can add the tab itself).
        """
        if hasattr(cls, "edit_handler"):
            return cls.edit_handler.bind_to_model(cls)

        tabs = []
        if cls.content_panels:
            tabs.append(ObjectList(cls.content_panels, heading=_("Content")))
        if cls.promote_panels:
            tabs.append(ObjectList(cls.promote_panels, heading=_("Promote")))
        if cls.settings_panels:
            tabs.append(ObjectList(cls.settings_panels, heading=_("Settings")))
        tabs.append(cls.get_routing_tab())

        edit_handler = TabbedInterface(tabs, base_form_class=cls.base_form_class)
        return edit_handler.bind_to_model(cls)

    # -- Serve-path dispatch --

    def _routing_trigger_satisfied(self, request):
        """Whether this request arms routing for the surface (consumer trigger)."""
        trigger = self.get_routing_trigger()
        return bool(trigger is not None and trigger.is_satisfied(request))

    def _has_live_routing_rules(self):
        """Whether the page hosts at least one rule that could route a visitor.

        Asks the same question the serializer answers, through the same code, so the gate
        can never let a page serve a resolver the serializer then empties — or withhold
        one whose rules resolve perfectly well in this locale.
        """
        return bool(usable_rules(self))

    def serve(self, request, *args, **kwargs):
        """Thin adapter: read the flags, hand them to ``decide_routing``, act on the answer.

        Policy lives in that pure function, not here. The ``user_routing`` switch is the
        outermost gate — off means canonical, exactly as today.
        """
        # Raw switch_is_active, deliberately not springfield.base.waffle.switch, which
        # treats a missing switch as settings.DEV — that would put every local dev on the
        # routing path. Checked here as well as in decide_routing so a dark page returns
        # before touching the database.
        if not waffle.switch_is_active(USER_ROUTING_SWITCH):
            return super().serve(request, *args, **kwargs)

        matched = None

        def has_server_match():
            # Keeps the match so the decision and the redirect share one computation.
            nonlocal matched
            matched = matched_target(self, request)
            return matched is not None

        # The database-backed flags are passed unevaluated; decide_routing calls them only
        # if its precedence reaches them.
        decision = decide_routing(
            routing_enabled=True,
            has_loop_breaker=bool(request.GET.get(LOOP_BREAKER_PARAM)),
            is_preview_admin=is_preview_request(request) and is_preview_admin(request),
            is_paused=lambda: RoutingConfig.is_paused_for(self),
            trigger_satisfied=self._routing_trigger_satisfied(request),
            is_canonical=self.is_routing_canonical,
            has_live_rules=self._has_live_routing_rules,
            matches_on_server=self.routing_matches_on_server(),
            has_server_match=has_server_match,
        )

        if decision == SERVE_REDIRECT:
            return redirect_to_target(request, matched)
        if decision == SERVE_RESOLVER:
            return render_resolver(request, self)
        if decision == SERVE_PREVIEW:
            preview_response = get_preview_response(request, self)
            if preview_response is not None:
                return preview_response
        # SERVE_CANONICAL (and any preview that produced nothing) — serve as today.
        return super().serve(request, *args, **kwargs)
