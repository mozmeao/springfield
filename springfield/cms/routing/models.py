# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Page-keyed routing schema.

Three models, all keyed to ``wagtailcore.Page`` so a single generic table set is
shared by every consumer page type — there is no per-consumer model, and adopting
routing adds no migration:

* ``RoutingRule`` — an ordered rule hosted by a canonical page, resolving to a
  target page that must be a descendant of that canonical.
* ``RoutingCondition`` — one ``<signal> <operator> <expected-value>`` clause; a
  rule's conditions form an ordered conjunction (AND).
* ``RoutingConfig`` — a per-page record carrying the ``routing_paused`` kill
  switch.

Save-time validation lives in ``clean()`` — server-side, not just admin JS.
"""

import re

from django import forms
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from modelcluster.fields import ParentalKey
from modelcluster.models import ClusterableModel
from wagtail.admin.panels import FieldPanel, InlinePanel
from wagtail.admin.widgets import AdminPageChooser
from wagtail.models import Orderable

from springfield.cms.routing.signals import OPERATORS, SOURCE_LABELS, Source, ValueType, registry
from springfield.cms.routing.value_lists import CLOSED_SET_SIGNALS, known_value_lists

# Operators that carry a comma-separated list of expected values (set membership).
_SET_MEMBERSHIP_OPERATORS = ("in", "not_in")

# What the client evaluator can parse, and deliberately no more: it coerces an unparseable
# boolean to false rather than ignoring it, so "ture" would save and match the opposite audience.
_BOOLEAN_LITERALS = frozenset({"true", "false", "1", "0"})
_INTEGER_RE = re.compile(r"^[+-]?\d+$")
# Bare (129), rv-prefixed (rv:129) and dotted (129.0.1), and nothing else — the same
# grammar as normalizeVersion() in evaluator.es6.js. Keep the two in step: a value this
# accepts but the client cannot parse becomes a rule that never fires.
_VERSION_RE = re.compile(r"^(?:rv:)?\d+(?:\.\d+)*$")


def signal_choices():
    """Signal choices for admin selects, grouped into optgroups by source.

    Returns Django's grouped-choices shape — ``[(source_label, [(name, name), …]), …]``
    — ordered by the ``Source`` enum, so the signal dropdown is organized by where each
    signal is read from (CDN geo / User-Agent / UITour / URL) instead of one flat list.

    A callable so choices stay in lockstep with the registry and adding a signal never
    generates a migration (Django serializes the reference, not the result).
    """
    grouped = {}
    for signal in registry:
        grouped.setdefault(signal.source, []).append((signal.name, signal.name))
    return [(SOURCE_LABELS[source], grouped[source]) for source in Source if source in grouped]


class ExcludingSelect(forms.Select):
    """A ``Select`` that always withholds one option value, enabling a form that narrows down options.

    Filters on *assignment*, not construction: ``ChoiceField`` pushes its own choices onto
    its widget whenever they are set, overwriting anything passed to the constructor.
    """

    def __init__(self, *args, excluded=None, **kwargs):
        self.excluded = excluded
        super().__init__(*args, **kwargs)

    @property
    def choices(self):
        return self._choices

    @choices.setter
    def choices(self, value):
        narrowed = []
        for choice_value, label in value:
            if isinstance(label, (list, tuple)):
                kept = [option for option in label if self.keeps(option[0])]
                if kept:
                    narrowed.append((choice_value, kept))
            elif self.keeps(choice_value):
                narrowed.append((choice_value, label))
        self._choices = narrowed

    def keeps(self, value):
        return value != self.excluded


class AllowingSelect(ExcludingSelect):
    """A ``Select`` that offers only the values in ``allowed`` (plus the blank option)."""

    def __init__(self, *args, allowed=(), **kwargs):
        self.allowed = frozenset(allowed)
        super().__init__(*args, **kwargs)

    def keeps(self, value):
        return value == "" or value in self.allowed


def condition_panels(arming_param=None, server_signals=None):
    """The per-condition panels, narrowing the signal dropdown where the surface needs it.

    A surface that matches on the server offers only ``server_signals``. A surface that arms
    on a query param withholds it instead: the resolver only ever runs with that param at its
    arming value, so a condition testing it is always true (or, for any other value, always
    false) and quietly does nothing. ``RoutingPageForm`` enforces both on save, since a
    narrowed widget is presentation only.
    """

    if server_signals is not None:
        widget = AllowingSelect(allowed=server_signals)
    elif arming_param:
        widget = ExcludingSelect(excluded=arming_param)
    else:
        return None
    return [
        FieldPanel("signal", widget=widget),
        FieldPanel("operator"),
        FieldPanel("expected_value"),
    ]


def rule_panels(target_page_types=None, arming_param=None, server_signals=None):
    """The per-rule inline panels, optionally restricting the target chooser.

    Framework-generic: a consumer narrows the target chooser to its own page type(s) by
    setting ``RoutingMixin.routing_target_page_types``; the descendant/self-target guards
    (model ``clean()`` + ``RoutingPageForm``) remain the correctness backstop. The
    condition panels are narrowed from the consumer's own trigger — see
    ``condition_panels``.
    """
    if target_page_types:
        target_panel = FieldPanel("target", widget=AdminPageChooser(target_models=target_page_types))
    else:
        target_panel = FieldPanel("target")
    return [
        FieldPanel("name"),
        FieldPanel("match_all"),
        target_panel,
        InlinePanel(
            "conditions",
            panels=condition_panels(arming_param, server_signals),
            heading=_("Conditions (all must match — AND)"),
            label=_("Condition"),
            help_text=_("Ignored while “Match all triggered visitors” is ticked above."),
        ),
    ]


def operator_choices():
    """All operator choices; per-signal legality is enforced in ``clean()``."""
    return [(operator.value, operator.label) for operator in OPERATORS.values()]


def localized_target(target, page):
    """The version of ``target`` that belongs in ``page``'s locale, or ``None``.

    Translating a page copies its rules with the *source* locale's target still stored, so
    without this a German canonical would route German visitors to the English variant.

    ``None`` — no counterpart in this locale — drops the rule and leaves the visitor on the
    canonical in their own language, which is the fail-safe outcome.
    """
    if target is None or target.locale_id == page.locale_id:
        return target
    return target.get_translation_or_none(page.locale)


class RoutingRule(ClusterableModel, Orderable):
    """An ordered routing rule hosted by a canonical page.

    ``ParentalKey`` to ``wagtailcore.Page`` means any consumer page type can host
    rules without its own model or migration. Priority is the ``sort_order``
    position; ties break by ascending id (older rule wins) so ordering is
    deterministic across database engines. There is no draft/status field — a rule
    exists iff its parent page is published.
    """

    page = ParentalKey("wagtailcore.Page", on_delete=models.CASCADE, related_name="routing_rules")
    target = models.ForeignKey(
        "wagtailcore.Page",
        # SET_NULL, not CASCADE: a rule whose target was deleted stays listed (with a broken
        # status) so an author can re-point it, where CASCADE would silently discard routing
        # config as a side effect of deleting a page. Not PROTECT either — Django checks
        # protected references across the whole subtree being deleted, so deleting any ancestor
        # of a rule-bearing page raised a ProtectedError that Wagtail does not catch, 500ing
        # the admin.
        on_delete=models.SET_NULL,
        # Nullable in the database only — the form still requires a target, so a rule cannot be
        # *authored* without one. Null means "the page this pointed at is gone".
        null=True,
        related_name="+",
        verbose_name=_("Target page"),
        help_text=_(
            "The page to route matching users to. Must be a descendant of this page. "
            "Deleting a target page clears it from its rules, so retire a variant by "
            "unpublishing it first and confirming routing has settled — never delete a live "
            "target mid-campaign."
        ),
    )
    name = models.CharField(
        max_length=255,
        blank=True,
        verbose_name=_("Rule name"),
        help_text=_("Optional label for this rule, shown in listings. Falls back to a summary of its conditions."),
    )
    match_all = models.BooleanField(
        default=False,
        verbose_name=_("Match all triggered visitors"),
        help_text=_(
            "Route every triggered visitor to the target. Any conditions on this rule are "
            "ignored while this is ticked. Matches before any rule below it."
        ),
    )

    class Meta(Orderable.Meta):
        ordering = ["sort_order", "pk"]
        verbose_name = _("Routing rule")
        verbose_name_plural = _("Routing rules")

    # Fields shown for each rule inside the "User Routing" tab. Rebuilt per-consumer to
    # scope the target chooser; this is the unrestricted default.
    panels = rule_panels()

    def __str__(self):
        if self.name:
            return self.name
        if self.match_all:
            summary = _("all triggered visitors")
        else:
            summary = ", ".join(str(condition) for condition in self.conditions.all()) or _("no conditions")
        # Interpolated as a whole so the label is not half-translated in a localized admin.
        return _("%(summary)s → target %(target)s") % {"summary": summary, "target": self.target_id}

    def clean(self):
        super().clean()
        errors = {}

        # The condition-floor (block an accidental empty match-everyone rule)
        # is enforced on the page form (RoutingPageForm), not here: modelcluster attaches
        # a rule's nested conditions only at save time, so a count check in this model
        # clean() can't see them during a Wagtail save and would reject valid rules.

        # Rules only fire on a canonical page; one attached to a variant is dead
        # config. Reuse the consumer's own canonical predicate via the
        # specific instance; page types without the hook are unaffected (defensive
        # getattr).
        if self.page_id:
            is_routing_canonical = getattr(self.page.specific, "is_routing_canonical", None)
            if callable(is_routing_canonical) and not is_routing_canonical():
                errors["page"] = _("Attach rules to the canonical page, not a variant.")

        # Target must be a strict descendant of the canonical the rule attaches to, judged on
        # the version of the target that would actually be served from this page — the same
        # resolution the serve path performs. Translating a page copies its rules with the
        # source locale's target still stored, so checking the raw target here would reject
        # every translated page's own rules: an error on a target the author never chose,
        # blocking a save they made for unrelated reasons.
        #
        # A target with no counterpart in this locale is left alone. The rule simply does not
        # fire on this page, which is the fail-safe outcome, and it starts working by itself
        # once the target is translated.
        if self.page_id and self.target_id:
            target = localized_target(self.target, self.page)
            # Self-targeting gets its own message rather than the generic descendant one.
            if target is not None and target.pk == self.page_id:
                errors["target"] = _("A rule cannot target its own page.")
            elif target is not None and not target.is_descendant_of(self.page):
                errors["target"] = _("The target page must be a descendant of the page this rule is attached to.")

        if errors:
            raise ValidationError(errors)


class RoutingCondition(Orderable):
    """One condition in a rule's conjunction.

    Tests one signal with one operator against an expected value. Negation is the
    operator's paired form ("is not", "not in", negated comparisons) — there is no
    rule-level NOT or OR.
    """

    rule = ParentalKey(RoutingRule, on_delete=models.CASCADE, related_name="conditions")
    signal = models.CharField(max_length=100, choices=signal_choices, verbose_name=_("Signal"))
    operator = models.CharField(max_length=20, choices=operator_choices, verbose_name=_("Operator"))
    expected_value = models.TextField(
        verbose_name=_("Expected value"),
        # TextField (not a capped CharField) so long in/not_in lists get a roomy,
        # multi-line textarea — the FieldPanel renders one automatically. No static
        # help_text: the dynamic per-signal help (condition-help.es6.js) is the primary
        # guidance and a static line here would compete with it.
        help_text="",
    )

    class Meta(Orderable.Meta):
        verbose_name = _("Condition")
        verbose_name_plural = _("Conditions")

    # Fields shown for each condition inside a rule's inline form.
    panels = [
        FieldPanel("signal"),
        FieldPanel("operator"),
        FieldPanel("expected_value"),
    ]

    def __str__(self):
        return f"{self.signal} {self.operator} {self.expected_value}"

    def expected_values(self):
        """The expected value(s) as a list.

        Set-membership operators accept a list entered one-per-line and/or comma-separated,
        so split on both newlines and commas (strip, drop empties). Single-value operators
        read the trimmed whole string.
        """
        if self.operator in _SET_MEMBERSHIP_OPERATORS:
            return [value.strip() for value in self.expected_value.replace("\n", ",").split(",") if value.strip()]
        value = self.expected_value.strip()
        return [value] if value else []

    def clean(self):
        super().clean()
        # The signal must be one the registry knows.
        if self.signal not in registry:
            raise ValidationError({"signal": _("Unknown signal “%(name)s”.") % {"name": self.signal}})
        signal = registry.get(self.signal)

        # The operator must be legal for the signal's value type.
        if not signal.allows_operator(self.operator):
            raise ValidationError(
                {"operator": _("Operator “%(operator)s” is not valid for the “%(name)s” signal.") % {"operator": self.operator, "name": self.signal}}
            )

        # Scalar types validate by grammar rather than membership: their domain is open,
        # but only some spellings survive the client's parsers.
        self._validate_scalar_values(signal)

        # An enum condition's expected value(s) must be members of the enum set.
        if signal.value_type is ValueType.ENUM:
            members = {enum_value.value for enum_value in signal.enum_values}
        else:
            # A STRING signal whose domain is fully known (locale / language / country) is an
            # enum in all but declaration — see value_lists. Its set is complete, so an
            # off-list value can never match at runtime and would leave the rule silently dead.
            members = set(known_value_lists().get(self.signal, ()))
            # An empty set for a signal that is meant to have one means the derivation broke
            # upstream, not that anything goes. Refuse the value rather than wave it through:
            # a rule saved without validation looks fine and never matches anyone. The message
            # names the real cause, since no value the author types can fix it.
            if not members and self.signal in CLOSED_SET_SIGNALS:
                raise ValidationError(
                    {
                        "expected_value": _("The list of valid values for “%(name)s” is unavailable, so this value cannot be checked. Report this.")
                        % {"name": self.signal}
                    }
                )

        if members:
            invalid = [value for value in self.expected_values() if value not in members]
            if invalid:
                raise ValidationError(
                    {
                        "expected_value": _("“%(value)s” is not a valid value for the “%(name)s” signal.")
                        % {"value": ", ".join(invalid), "name": self.signal}
                    }
                )

    def _validate_scalar_values(self, signal):
        """Reject expected values the client could not parse as this signal's type.

        Boolean is the one that misroutes rather than failing closed — see ``_BOOLEAN_LITERALS``.
        """
        if signal.value_type is ValueType.BOOLEAN:
            invalid = [value for value in self.expected_values() if value.strip().lower() not in _BOOLEAN_LITERALS]
            message = _("“%(value)s” is not a true/false value. Use true, false, 1 or 0.")
        elif signal.value_type is ValueType.INTEGER:
            invalid = [value for value in self.expected_values() if not _INTEGER_RE.match(value.strip())]
            message = _("“%(value)s” is not a whole number.")
        elif signal.value_type is ValueType.VERSION:
            invalid = [value for value in self.expected_values() if not _VERSION_RE.match(value.strip())]
            message = _("“%(value)s” is not a version number. Use forms like 145 or 145.0.1.")
        else:
            return

        if invalid:
            raise ValidationError({"expected_value": message % {"value": ", ".join(invalid)}})


class RoutingConfig(models.Model):
    """Per-page routing settings — a 0-or-1 record keyed to the page.

    Holds the ``routing_paused`` kill switch and leaves headroom for future per-page
    routing settings. Keeping the kill switch here (not on the routing mixin) is what
    keeps the mixin field-free and the whole PR at a single migration. A missing record
    reads as *not paused*.

    One record per page is enforced by a database constraint. The admin panel's ``max_num=1``
    is presentation only: two editors who open the same page before either saves would
    otherwise create two rows, and whichever the pause read happened to see first would win.
    """

    page = ParentalKey("wagtailcore.Page", on_delete=models.CASCADE, related_name="routing_config")
    routing_paused = models.BooleanField(
        default=False,
        verbose_name=_("Pause routing"),
        help_text=_(
            "When enabled, routing is bypassed and canonical content is served directly. "
            "Takes effect when you publish the page — a draft save stages it, like any other "
            "change. Previews still work."
        ),
    )

    class Meta:
        verbose_name = _("Routing configuration")
        verbose_name_plural = _("Routing configurations")
        constraints = [models.UniqueConstraint(fields=["page"], name="unique_routing_config_per_page")]

    def __str__(self):
        return f"RoutingConfig for page {self.page_id} (paused={self.routing_paused})"

    @classmethod
    def is_paused_for(cls, page):
        """Whether routing is paused for ``page``. A missing record reads as not paused.

        Any row saying paused counts, so a duplicate left by a database predating the
        uniqueness constraint cannot shadow a pause by being read first.
        """
        return any(config.routing_paused for config in page.routing_config.all())
