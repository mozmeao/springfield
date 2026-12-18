#!/bin/bash

# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

# Run manage.py for the Django pre-commit hooks: with the host's python when
# it can load the settings, otherwise in the app container (Docker development).
if python -c "import springfield.settings" >/dev/null 2>&1; then
    exec python manage.py "$@"
fi
# -T: git hooks have no TTY, and the app service sets tty: true.
exec docker compose run --rm -T app python manage.py "$@"
