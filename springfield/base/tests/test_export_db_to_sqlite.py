# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from django.apps import apps

from springfield.base.published_export import EXCLUDED_MODELS, EXPORT_RULES


def test_every_model_is_exported_or_explicitly_excluded():
    all_labels = {model._meta.label for model in apps.get_models()}
    unclassified = all_labels - EXPORT_RULES.keys() - EXCLUDED_MODELS.keys()
    assert unclassified == set()


def test_no_model_is_both_exported_and_excluded():
    assert EXPORT_RULES.keys() & EXCLUDED_MODELS.keys() == set()


def test_users_and_revisions_are_excluded():
    assert {"auth.User", "wagtailcore.Revision"} <= EXCLUDED_MODELS.keys()
