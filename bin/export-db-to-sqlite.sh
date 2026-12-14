#!/bin/bash -e

# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Exports the postgres database to a sqlite file, which can be copied to the
# cloud bucket for consumption by web pods.

# CRITICAL: requires DATABASE_URL in the environment (or temporarily set at the
# time of running), pointing to the source *Postgres* DB

# Usage if you have DATABASE_URL in your Environment:
# cd /path/to/checkout/of/springfield/
# ./bin/export-db-to-sqlite.sh /path/to/output.db

# Usage if you do not have DATABASE_URL in your Environment:
# cd /path/to/checkout/of/springfield/
# DATABASE_URL="postgres://user:pass@host:5432/springfield" ./bin/export-db-to-sqlite.sh /path/to/output.db

# If you want to run this in debug mode, insert `bash -ex` (without quotes) before ./bin/

# Set up a variable to point to the new output DB

output_db=$1

# We'll use this sentinel to track success, along with a helper function that
# checks the most recent return code and the sentinel are 'truthy'/happy

all_well=true

check_status_and_handle_failure() {
    if [[ $? -ne 0 || $all_well == false ]]; then
        echo "[ERROR] There was a problem with the export process: $1"
        echo "Deleting export DB"
        rm -f $output_db
        exit 128
    fi
}

# There are some tables that get auto-populated - eg via Django migrations -
# that we need to purge to ensure there are no conflicts with the data we load
# in from the source DB.
# We define these up here for easier exensibility.

tables_to_wipe_after_initial_migrate=(
    "django_content_type"
    "django_session"
    "auth_group_permissions"
    "auth_group"
    "auth_permission"
    "product_details_productdetailsfile"
)

# We should be reading data from a Postgres DB. Are we configured appropriately?
ACTIVE_DATABASE=$(python manage.py shell -c "from django.conf import settings; print(settings.DATABASES['default']['ENGINE'])")

if [[ $ACTIVE_DATABASE != *"postgres"* ]]; then
    echo "ERROR: Django's active database does not point to a Postgres database."
    all_well=false
fi

check_status_and_handle_failure "Getting source Postgres database"
echo "Checked that source DB is Postgres"

# Back up DATABASE_URL, to restore later
export ORIGINAL_DATABASE_URL=$DATABASE_URL

# Dump out to JSON Lines from the default, source DB.
# JSON Lines rather than JSON because loaddata's json deserializer parses the
# whole fixture into memory before saving anything, so memory use would grow
# with the size of the export. The jsonl deserializer reads one object per line.
echo "Dumping JSON Lines from the source DB:"

python manage.py dumpdata \
    contenttypes \
    --format jsonl \
    --output /tmp/export_contenttypes.jsonl || all_well=false

check_status_and_handle_failure "Dumping contenttypes"

python manage.py dumpdata \
    wagtailcore.Locale \
    --format jsonl \
    --output /tmp/export_wagtail_locales.jsonl || all_well=false

check_status_and_handle_failure "Dumping wagtailcore.Locale"

# Dump only published, public rows. To add or exclude models, edit
# springfield/base/published_export.py.
python manage.py dump_published_data --output /tmp/export_remainder.jsonl || all_well=false

check_status_and_handle_failure "Dumping main data"

# Prep a fresh sqlite DB with schema, deleting the original
echo "Setting up a fresh Sqlite DB ($output_db) and running migrations:"

rm -f $output_db || all_well=false

export DATABASE_URL=sqlite:///$output_db  # Note that the three slashes is key - see dj-database-url docs

check_status_and_handle_failure "Setting up new output DB at $output_db"

PROD_DETAILS_STORAGE=product_details.storage.PDFileStorage \
SQLITE_EXPORT_MODE=True \
    python manage.py migrate || all_well=false

check_status_and_handle_failure "Running Django migrations"

# We want to use all the data from the JSON, so let's drop the rows
# that have been automatically populated during migrate, including all the Wagtail
# ones, except for wagtailsearch's tables because there's a virtual table that
# causes fatal problems when loading data if it's empty. We'll update this later
# in this script

for table in $(sqlite3 $output_db ".tables 'wagtail%'")
do
    if [[ $table != wagtailsearch_* ]]; then
        sqlite3 $output_db "DELETE FROM $table;"
        echo "Purged default-added data from: $table"
    fi
done

# Let's also purge the the Django ones we lined up for cleaning earlier
for table in "${tables_to_wipe_after_initial_migrate[@]}"
do
    sqlite3 $output_db "DELETE FROM $table"
    echo "Purged default-added data from: $table"
done

# Don't forget to reset sequences
sqlite3 $output_db "VACUUM";

echo "Purged data that was automatically added via Django/Wagtail migrations"

# Load the data, getting the contenttypes table in first
PROD_DETAILS_STORAGE=product_details.storage.PDFileStorage \
SQLITE_EXPORT_MODE=True \
    python manage.py loaddata \
        "/tmp/export_contenttypes.jsonl" \
        "/tmp/export_wagtail_locales.jsonl" \
        "/tmp/export_remainder.jsonl" \
        || all_well=false

check_status_and_handle_failure "Loading data from JSON"

python manage.py rebuild_references_index
check_status_and_handle_failure "Running rebuild_references_index"

python manage.py wagtail_update_index
check_status_and_handle_failure "Running wagtail_update_index"
echo "Rebuilt Wagtail object reference helper and search index"

export DATABASE_URL=$ORIGINAL_DATABASE_URL
echo "Restored original DATABASE_URL to $DATABASE_URL"

check_status_and_handle_failure "Checking all_well at the end of the run"

echo "Export to $output_db successful"

echo ""
echo "NOTE: Translation linking is not run automatically."
echo "To link translated pages so they appear connected in the Wagtail admin, run:"
echo "  DATABASE_URL=sqlite:///$output_db python manage.py link_translations_after_export"
echo "This takes a few minutes to complete."
echo ""

# If all is well, ping DMS to avoid an alert being raised.
if [[ -n "${DB_EXPORT_SCRIPT_DMS_URL}" ]]; then
    curl -m 10 --retry 5 "${DB_EXPORT_SCRIPT_DMS_URL}"
    echo "Pinged snitch"
fi
