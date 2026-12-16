# Repository Guidelines

## Project Structure & Module Organization

Springfield is a Django monolith: core apps, views, and templates live in `springfield/`. Shared helpers sit in `lib/`, while automated checks and integration flows reside in `tests/`. Front-end source (Sass, JS, icons) lives under `media/`; webpack entry points are in `assets/`, and collected output is in `static/`. Infrastructure and localization assets are under `docker/`, `docs/`, and `l10n/`—update them when deployment or translation changes land.

## Build, Test, and Development Commands

Review the full setup notes in the platform docs (`https://mozmeao.github.io/platform-docs/`) before first use - cache these if you can.

Copy `.env-dist` to `.env`, then run `make preflight` to install Python deps and pull the latest content bundle.
`make run` launches the Docker Compose stack (web plus asset builders); most `make` commands execute inside containers.

For local-only loops, `npm start` serves Django and webpack with live rebuilds, and `pytest springfield` runs backend tests without Docker.

Use `make test` for the containerized pytest + Jasmine suite, `uv run pytest springfield` for the quick "bare metal" Django tests and `npm run lint` to mirror the CI lint container.

## Coding Style & Naming Conventions

Python targets 3.13 with Ruff enforcing ≤150-character lines and import ordering of Django → third-party → first-party.

Prefer snake_case for functions, `CamelCase` for Django classes, and descriptive template names under `springfield/<app>/templates/`.
JavaScript follows the ESLint + Prettier ruleset with `const`/`let`; run `npm run format` before committing.

Sass in `media/css/` keeps the existing block–element naming pattern.

Python imports live at module level. An inline import (anywhere inside a function or class) is only acceptable to break a circular import, and it MUST be accompanied by a comment saying so.

### CSS

* Don't comment CSS. Selectors and class names are enough for a developer to find the elements and observe the resulting behavior; comment only a rule whose effect would genuinely surprise a reader (a browser quirk, an override that looks removable).


## Writing Code for the Next Reader

Code here is read far more often than it is written. Optimise every change for the person who opens the file months from now with no context — favour fewer, clearer lines over clever or defensive ones.

**Names carry the meaning.** Every function, method, variable and template variable gets a full, descriptive name: no single letters (`n`, `i`), no abbreviations (`rt_soup` should be `rich_text_soup`). Reserve a leading underscore for genuinely private class or module members — module-level helpers in migrations, fixtures and tests get plain descriptive names. Avoid names that shadow stdlib modules (an `html` argument sitting next to `import html`). If a comment is needed to explain what something is, rename it instead.

**Function and method names start with a verb, and the verb tells a query from a command.** A reader should know from the name alone whether calling it can change anything. A function that only reads its arguments and returns something derived from them is a query: `get_` (`get_youtube_video_id`), `is_`/`has_` for a boolean, `build_` for a new unsaved object. A function that changes state — writes to the database or storage, calls a network service, mutates its arguments or a shared object such as the request — names that action: `create_`, `get_or_create_`, `download_`, `save_`, `set_`, `start_`. Never give a state-changing function a query's name: `poster_image(value)` that downloads and stores a thumbnail should be `get_or_create_poster(value)`. Framework hooks (`clean`, `save`, `get_context`) keep the names the framework calls them by.

**Docstrings say what and why, briefly.** A docstring covers what the function does, its purpose, and anything a caller must know (e.g. "runs in its own transaction so a failure rolls back cleanly"). Leave out implementation history, justification of the design, and descriptions of what other functions do with the result.

**Comments are for genuinely non-obvious logic.** Delete comments that restate the code. Keep the ones that explain a decision a reader would otherwise second-guess.

**Comments and docstrings must stand on their own.** Never reference anything outside the code: spec or plan documents, requirement labels (`R5`), ticket IDs, "the design says…". Those go stale the moment the document moves and mean nothing to someone reading only this file.

**Don't fragment linear logic into many small helpers.** A reader should be able to follow the logic from the code entity that orchestrates it. Functions should have simple and explicit contracts, perform specialized actions and return meaningful objects. By following the main entry point, the reader should be able to glace the key actions involved in the logic by reading the fuctions that get called and the objects exchanged by them.

**Avoid arguments that significantly change methods behavior.** When one caller needs a shared method to behave differently, consider adding a new method with a name that makes it explicit that it is a different use case. If a docstring has to explain what shape an argument takes or what it overrides, the argument is in the wrong place. When in doubt about fagmenting the logic into too many small methods or keeping everything together in a long one with multiple conditions, evaluate if the code can be read in logical units grouped by use cases and context.

**Prefer returning a single value in methods.** A function should return a single value described by its name. Only return tuples when the values compose a logical unit that is only used as such. Prefer `NamedTuple`s when returning multiple values.

**Add type annotations.** Functions and methods you add or change get parameter and return type annotations. Leave untouched signatures alone.

**Never describe code that no longer exists.** After a refactor, re-read the docstrings and comments you touched and strip references to the previous shape of the code. Prefer deleting an obsolete comment, branch or test over leaving it beside its replacement.

**The MPL license header stands alone.** Close the license comment, leave a blank line, then open a second comment block for the file's own documentation. Applies to every file type carrying the header — Jinja `{# #}`, Python `#`, CSS/JS `/* */`. Tooling matches the header verbatim, so it must be identical across files.

## Templates

Templates are Jinja2 with the `includecontents` component syntax (`<include:component-name>`).

* Pass conditional values to `<include:component>` attributes as a pure expression, never `{% if %}` inside the attribute string. The latter is wrapped in `_EscapableValue`, which is always truthy even when it renders empty, so `{% if attr %}` in the component silently breaks.

  ```jinja
  {# Wrong #}
  prev_url="{% if has_previous() %}?page={{ previous_page_number() }}{% endif %}"
  {# Correct #}
  prev_url="{{ '?page=' ~ previous_page_number() if has_previous() else '' }}"
  ```

* A component without a `{# props #}` block inherits the full parent context; declaring props isolates it.
* When a template iterates over child blocks, render each through the block's own template rather than re-implementing its markup.
* A new block gets its own component template, even when it shares classes with an existing one.
* Don't hardcode user-facing text (brand names, `aria-label` values) in templates; take it from the content.

## Testing Guidelines

Pytest expects files named `test_<feature>.py` beside code or in `tests/unit/` or `tests/functional/`.
Use markers such as `cdn`, `smoke`, or `skip_if_firefox` to scope runs (e.g., `pytest -m "not cdn"`). `npm run jasmine` rebuilds assets via `webpack.test.config.js` and runs front-end unit coverage. `make test` is the containerized umbrella; browser flows in `tests/playwright/` require QA coordination before extending.

Pass `--reuse-db` on every local `pytest` run — creating the test DB replays slow Wagtail page-revision data migrations and costs ~20-25s per run.

**Write the failing test first** for every feature and bug fix, then the code that makes it pass.

**Tests describe the code as it is now.** Assert what the code does; never assert that removed behaviour is absent ("the count badge is no longer rendered", "field X is gone"). A negative assertion about history passes forever while documenting nothing, and the next reader has no context for what was removed. When a change makes a test describe behaviour that no longer exists, rewrite it to the new behaviour or delete it.

**Don't test what a definition declares.** A test that reads a settings value from the implementation of a framework's entity only restates the definition. A Block/Field/View's `label`, `help_text`, `default`, `choices`, etc, are properties handled by the framework. The test passes whenever the definition and the test say the same thing.

**Each test builds only the data it needs.** Write a small pytest fixture with the minimal objects under test. The shared page fixtures in `springfield/cms/fixtures/` are reserved for tests that render a full page and assert on the resulting HTML — a test of a model helper, a validation rule or a block value should not pull in topics, tags, images and every block type.

**Keep assertions where they are rendered.** All content checks for one rendered element (href, classes, data attributes, children) belong inside the single test that renders it, not behind `_get_element(soup)` helpers. Separate test functions are for orthogonal concerns. Where the same component is asserted across many tests, use and extend the shared module-level `assert_*` helpers (see `springfield/cms/tests/test_blocks.py`) rather than adding private per-file ones.

**Never assert on translatable strings.** A test that checks rendered text can break for reasons unrelated to the code under test. Assert on things that don't change with locale: hrefs, element counts, data attributes, and classes or IDs. If no stable hook exists, add a class with the `qa-` prefix (e.g. `qa-desktop-list`) for the test to target. When locale-specific behaviour is the point of the test, assert only that one value (an href, which template was rendered), not the surrounding copy. Text the test creates itself (a snippet label, a block's `custom_label`, a page title built by a factory) is not translatable copy.

**Assertions are explicit.** Expected values come from the fixture data, never hardcoded content text (headings, labels, URLs); only strings the code itself generates (CSS classes, analytics-ID suffixes) are written literally. Don't rebuild expected values with the same logic as the code under test. Call `assert_*` helpers with keyword arguments.

**Values being asserted are explicit.** Keep `assert` statements relatively simple. If the expected or actual value involves a long or complex calculation, then extract it into a variable above the assertion. There must be enough context to easily understand what an expected value represents. Prefer multiple assertions over a single assertion on an iterable, except for iterables with simple elements, like literals or well named variables.

**Extend before adding.** Prefer adding a case to an existing fixture and updating its tests over creating new fixtures and test functions for the same component.

**Tests go where the code's tests already are.** Look for test files that already exist for that code. Don't start a per-feature test file. Before adding an end-to-end test, check whether an existing unit test already covers it.

**Don't commit tests for migrations.** Test a migration's own helper functions with doctests in the migration file, so they're deleted along with the migration. CI doesn't run doctests, so run them with `pytest --doctest-modules <migration file>`. Check the migration against a database locally before merging, and keep those tests out of the commit. The older migration tests in `springfield/cms/tests/` predate this rule and aren't a pattern to follow.

**A test that something is left out first shows it exists.** Assert the precondition (the page exists and is live, or is listed before the change) before asserting it's excluded, so the test can't pass on an empty fixture.

**Follow instructions on "Writing Code" for test helpers.** In particular, the rules about functions: function and method names start with a verb; functions should have simple and explicit contracts, perform specialized actions and return meaningful objects; a function should return a single value described by its name.

**It must be obvious what use case a test parameter represents.** Do not fragment fixtures into small helpers if it obscures the end test entity. Fixtures and helper functions which represent objects must name that type of object, rather than just the state it is in.

**Use BeautifulSoup for HTML parsing rather than regex.** When parsing HTML in tests, use the `BeautifulSoup` package rather than regex or basic string parsing (e.g. `rsplit`). Additionally, prefer `BeautifulSoup`'s `select_one` and `select` functions over `find`.

**Mark query-count tests that render placeholder images.** In tests, the shared placeholder images from `get_placeholder_images()` skip the rendition pre-generation `SpringfieldImage.save()` does, so rendering one inserts its renditions during the render. A `django_assert_num_queries` or `django_assert_max_num_queries` block that renders a placeholder would count those inserts, which production never makes. Mark such tests `@pytest.mark.pregenerated_renditions` to keep pre-generation on.

### Page fixtures

CMS page fixtures in `springfield/cms/fixtures/` must stay translatable:

* Fetch or create pages with `get_or_create_page()` from `base_fixtures.py`.
* Wrap block data reused within a page in `with_fresh_ids()`. Duplicate block IDs collapse wagtail-localize segment paths and break translation.
* Keep fixture dicts schema-complete: use `""` for optional fields rather than omitting them or using `None`, which wagtail-localize can't extract.
* Add every new page fixture to `PAGE_FIXTURES` in `springfield/base/fixtures/registry.py` so `test_fixture_page_translation.py` covers it.

## Workflow guidelines

When working on a feature or fix, work on a dedicated branch whose name is prefixed with the relevant issue number (or nothing) and then is a kebab-cased short term for the branch. Ask for the issue ID and a short summary, turning "12345" and "Amend CSS shadows for nav" to "12345--amend-css-shadows-for-nav". Use the Issue ID to generate a URL for it (<https://github.com/mozmeao/springfield/issues/ISSUE_ID>) and see if the description helps you work on the task.

When the work comes from a Jira ticket instead, prefix the branch with the ticket ID, turning "WT-1891" and "Image tags" into "WT-1891-image-tags", and read the ticket at <https://mozilla-hub.atlassian.net/browse/TICKET_ID>.

Always offer to run the tests after the work appears to be complete.

## Writing Prose

Applies to everything written for a person: replies, PR descriptions and comments, tickets, team-context pages, docstrings. A reader should understand each sentence on the first pass.

**Don't stack possessives or relative clauses on one subject.** "Wagtail's page chooser's own form, which the listing reuses, rejects it" makes the reader unwind three layers before reaching the verb. Name the thing, then say what it does, one fact per sentence: "The listing reuses Wagtail's page chooser form. That form rejects it." Never use "own" to tell two things apart ("the intro's own element", "Wagtail's own Usage count"); name the specific thing instead ("the `.fl-intro` element", "the Usage count Wagtail shows on the image").

**Say what changes, objectively.** Describe what the code now does differently ("blog pages without translations no longer get hreflang links"), not the qualities of the change ("cleaner hreflang handling").

**The comment states facts about this code, not abstract intentions.** A comment that could come from a design document ("A choice the editor makes is theirs to keep") may not specify anything a reader can act on or infer about the rules on the code. Replace it with what the code does, or what breaks without it — "Once the editor has made a choice, unticking the subtree box must not revert it."

## Commit & Pull Request Guidelines

Keep commit titles short, imperative, and linked to issues when available (e.g., `Tighten hero metrics (#16595)`). Focus diffs and note migrations, toggles, or telemetry changes. Flag rollout considerations when touching configuration under `docker/`, `**/migrations/` or monitoring.

### Writing PR descriptions

Keep all four headings from `.github/PULL_REQUEST_TEMPLATE.md`. Answer one that does not
apply with `n/a` — one word is a complete answer, and inventing content to fill a heading is
worse than admitting it is empty.

A description directs the reviewer's attention. It does not restate the diff, and it does not
explain this codebase back to the team that owns it. Check what actually changed
(`git diff --stat main...`, plus a scan for migrations, fixtures, config, and deletions —
these are the categories most likely to hide a consequence a stat diff won't show) before
writing, so the description matches reality.

Take length out of describing the change.

**One-line summary.** One or two sentences: what the change does, and why where the title
does not already make that obvious. Compress rather than qualify. " Add compact-input class
for narrower input fields" beats "Add a reusable `.compact-input` CSS class to
narrow admin number fields that only ever hold a few digits, instead of rendering
full-width" — 21 words and two subordinate clauses to say less than eight.

**Significant changes and points to review.** Short bullets, most significant first, one
clause each. Nest a sub-bullet where a consequence needs one; never go past two levels. A
single sentence is right where the change is one idea, and a short paragraph is right
where the reviewer needs domain context the diff cannot give — #1813 explains that editors
keep several "General" WNPs published at once, which is why the filter had to move off the
slug.

Name a file where the file is the point — "Remove the unused wagtail-admin.scss",
"Add regenerate_analytics_ids() to cms/blocks.py" — and prefer the bare
filename when it identifies the thing on its own.

Rejected — #1791 as first drafted:

> - **Page-level validation** (`springfield/cms/models/base.py`) — every sample-rated
>   Conditional Display block on a page must share the same rate. **This is the most critical
>   part to review** — it's new validation that runs on every page save across the whole CMS.

Replacement — #1791 as merged:

> - Adds sample_rate field on ConditionalDisplayBlock (DecimalBlock, 0.01-100%).
> - Multiple components can be displayed based on sample-rate but the sample rate must match.
>   - Page.clean() now rejects a save if two sample-rated blocks on the same page disagree.

- Say what changed. Add why only where the change does not already imply it.
- Do not rate your own change. No "low risk", "mechanical", "straightforward", "nothing here
  is riskier than a CSS tweak", and never a reflexive "this is the most critical part to
  review" — most PRs have no such thing, and a rating carries nothing a reviewer can act on.
- Do flag a change that is genuinely high-risk or wide blast radius, in one line, stating its
  reach as a fact rather than a rating: a data migration, a schema change, something hard to
  undo, or behaviour that reaches past the scope the summary names. "The copy hook now
  regenerates these fields on every page copy, of every page type" earns that line.
  Validation that only fires on the blocks this PR adds does not. When nothing qualifies,
  say nothing — silence is the normal case.
- A side-effect worth knowing about but not risky — a duplicate file deleted, a stray
  reference removed — is a plain bullet like everything else.
- Fold low-risk, mechanical fallout — updated fixtures, ported static pages, renamed CSS —
  into its own short item, kept brief and after the substantive bullets, so it doesn't crowd
  out what the reviewer actually needs to think about.
- Flag genuine uncertainty about your own work — "I'm not sure this handles the RTL case" —
  distinct from rating risk. Risk-rating is banned above; naming a real unknown is not, and
  is often the most useful sentence in the description.
- Never explain mechanics the team already knows: why no migration was generated, how this
  project's StreamField subclass behaves, what an existing template loop does.
- Never describe your own process. Not which approach you tried first, not what a review
  caught, not that the branch is stacked on another PR. Two things that look similar but are
  worth keeping: deliberately deferred scope — "Bare template changes for the new layouts
  (no styles yet)" — and a port's provenance — "Ported from mozmeao/springfield#1570".

**Issue / Bugzilla link.** The full tracker URL, or `n/a`. List all of them where a change
closes more than one, and give the context on a cross-reference: "Follow-up to
#1813, fixing the issue pointed out by <comment URL>".

**Testing.** What a reviewer does by hand to check this. The one section worth expanding.

- Open with prerequisites where there are any: "Make sure you have GCP/DNT disabled", "get
  prod DB (or set up a referral hub page with an image on it locally)".
- Include setup commands a reviewer must run to see the change at all —
  `./manage.py load_page_fixtures`, `migrate`. Leave out test and lint commands: `pytest`,
  `npm run jasmine` and `stylelint` only re-check what CI already checked.
- Give the URL to load. Deep-link to the specific fixture page where there is one, with the
  expected result after it.
- One step per thing to verify, phrased as a check — "Check an error displays when two blocks
  disagree on sample rate", not "set two blocks to different rates → save is rejected, error
  names both blocks". `- [ ]` checkboxes where the reviewer is working through a list.
- Point to the pattern-library or Flare-docs demo when a changed or new block has one — e.g.
  "Pattern library at `/pattern-library/` → the new 'Sample rate' variants render as
  described." This is a manual visual check, not a CI command, so it belongs here.
- Run every command and load every URL you put under Testing before listing it, and name
  where its result shows up. An unchecked step costs the reviewer more than a missing one.
- Ask plainly for a close look when you want one: "Look at this one pretty closely please, it
  changes the thanks page."

A complete example — #1823, in full, as the shape to aim for:

> ## One-line summary
>
> Enforce good practices for image titles and descriptions.
>
> ## Significant changes and points to review
>
> - Add a new `is_decorative` field `SpringfieldImage`
> - Make the description field required when an image isn't decorative
> - Reject image titles that look like file names
> - Remove Wagtail's default behavior to use the image's file name as the title
> - Render an empty `alt` attribute for images flagged as decorative
>
> ## Issue / Bugzilla link
>
> https://mozilla-hub.atlassian.net/browse/WT-1715
>
> ## Testing
>
> - Edit any image and check the "Image is decorative" checkbox
> - Load a page that uses the image and verify that it renders an empty `alt` attribute
> - Upload a new image from a page editor and check that the form doesn't pre-fill the title
>   field with the image file name
> - Verify that the form rejects an empty description
> - Check the "Image is decorative" checkbox and verify that the form accepts an empty
>   description
> - Do the same on the multiple image upload form (`/cms-admin/images/multiple/add/`)

166 words. Five bullets, each one clause. Backticks on identifiers, none on prose. No bold,
no em-dashes, no repo paths, no risk rating, no test commands. Testing is six imperative
checks an editor could follow without reading the diff.

## Security & Configuration Tips

* Keep secrets out of version control.
* Use a 12-Factor App pattern and an .env file.
* Where necessary (eg JSON credential files) store machine-specific credentials in `local-credentials/`.
* Install the local git hooks via `make install-custom-git-hooks`.
* If a changeset includes a GitHub Action or Workflow, use [Zizmor](https://zizmor.sh/) to check it for security issues before considering the work complete.

## Wagtail CMS

* When planning Wagtail work, remember that <https://docs.wagtail.org/en/stable-8.1.x/llms.txt> and the full version at <https://docs.wagtail.org/en/stable-8.1.x/llms-full.txt> contain LLM-appropriate documentation.
* If the version of Wagtail (not counting patch releases) in `pyproject.toml` doesn't match the version in the LLM-appropriate URLs mentioned, please update this AGENTS.md then load the new info
* When a change adds or modifies something CMS editors interact with (blocks, block fields, page types, snippets), add a dated entry to the top of `CMS_CHANGELOG.md`. Refactors and changes that editors cannot see don't need one.

## LLM assistance

* When committing code, do not list the LLM as a co-author - it is a tool, not a developer. All code committed is the responsibility of the human developer using the LLM. This is in line with <https://firefox-source-docs.mozilla.org/contributing/ai-coding.html>
* When an agent posts replies to PR review comments on GitHub, prefix each reply with its name - eg `Claude: ` or `Copilot:`.
