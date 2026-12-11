# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from pathlib import Path

from django.core import serializers
from django.core.management.base import BaseCommand

from springfield.base.published_export import ExportContext, iter_export_objects


def build_export_context() -> ExportContext:
    return ExportContext()


class Command(BaseCommand):
    help = "Write the published content of the site to a JSONL file, for the public SQLite export."

    def add_arguments(self, parser):
        parser.add_argument("--output", required=True, help="Path of the JSONL file to write.")

    def handle(self, *args, output, **options):
        output_file = open(output, "w", encoding="utf-8")
        try:
            with output_file:
                serializers.serialize("jsonl", iter_export_objects(build_export_context()), stream=output_file)
        except BaseException:
            Path(output).unlink(missing_ok=True)
            raise
