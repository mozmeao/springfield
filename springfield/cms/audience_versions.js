/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/* global document, Event, MutationObserver, Option */

// POC: shows an Audience versions block's versions as tabs, warns about audiences no version
// covers, and switches the preview to an audience that sees the active tab.
(function () {
    const PLATFORMS = [
        ['windows', 'Windows'],
        ['osx', 'macOS'],
        ['linux', 'Linux'],
        ['android', 'Android'],
        ['ios', 'iOS']
    ];
    const BROWSERS = [
        ['is-firefox', 'Firefox'],
        ['not-firefox', 'Not Firefox']
    ];
    const LABELS = Object.fromEntries([...PLATFORMS, ...BROWSERS]);
    const VISITORS = PLATFORMS.flatMap(([platform]) =>
        BROWSERS.map(([browser]) => [platform, browser])
    );

    const style = document.createElement('style');
    style.textContent = `
        .audience-tabs { display: flex; flex-wrap: wrap; gap: .25rem; margin-bottom: .75rem; border-bottom: 1px solid var(--w-color-border-furniture); }
        .audience-tab { padding: .5rem .9rem; border: 1px solid transparent; border-bottom: 0; border-radius: .3rem .3rem 0 0; background: none; color: var(--w-color-text-label); font-weight: 600; cursor: pointer; margin-bottom: -1px; }
        .audience-tab[aria-selected="true"] { background: var(--w-color-surface-page); border-color: var(--w-color-border-furniture); color: var(--w-color-text-link-default); }
        .audience-tab--add { color: var(--w-color-text-link-default); font-weight: 400; }
        .audience-tab--single { cursor: default; }
        .audience-menu { position: relative; margin-inline-start: auto; }
        .audience-menu__list { position: absolute; inset-inline-end: 0; top: calc(100% + .25rem); z-index: 100; min-width: 16rem; max-width: 26rem; max-height: 60vh; overflow-y: auto; padding: .25rem; background: var(--w-color-surface-page); border: 1px solid var(--w-color-border-furniture); border-radius: .3rem; box-shadow: 0 .25rem 1rem rgb(0 0 0 / 15%); }
        .audience-menu__item { display: block; width: 100%; padding: .5rem .75rem .5rem 1.75rem; border: 0; border-radius: .2rem; background: none; color: var(--w-color-text-context); text-align: start; cursor: pointer; position: relative; }
        .audience-menu__item:hover, .audience-menu__item:focus-visible { background: color-mix(in srgb, var(--w-color-text-context) 10%, transparent); }
        .audience-menu__item[aria-checked="true"] { font-weight: 700; }
        .audience-builder { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .25rem; padding: .75rem; border-top: 1px solid var(--w-color-border-furniture); }
        .audience-builder__heading { flex-basis: 100%; margin: 0; font-weight: 700; font-size: .875rem; }
        .audience-builder select { flex: 1; min-width: 6rem; }
        .audience-menu__item[aria-checked="true"]::before { content: "✓"; position: absolute; inset-inline-start: .6rem; }
        .audience-tab__delete { margin-inline-start: .5rem; padding: 0 .25rem; border-radius: .2rem; color: var(--w-color-text-label); font-weight: 400; }
        .audience-tab__delete:hover { background: var(--w-color-critical-100, #fde9e9); color: var(--w-color-critical-200, #cd4444); }
        .audience-coverage { margin: 0 0 .75rem; padding: .5rem .75rem; border-radius: .3rem; font-size: .875rem; }
        .audience-coverage--missing { background: var(--w-color-surface-warning, #faecd5); color: var(--w-color-text-context); }
        .audience-coverage--ok { background: var(--w-color-surface-success, #e0fbf4); color: var(--w-color-text-context); }
    `;
    document.head.appendChild(style);

    function readAudience(child) {
        return {
            mode:
                child.querySelector('select[name$="-audience-platform_mode"]')
                    ?.value || 'include',
            platforms: [
                ...child.querySelectorAll(
                    'input[name$="-audience-platforms"]:checked'
                )
            ].map((input) => input.value),
            browser:
                child.querySelector('select[name$="-audience-browser"]')
                    ?.value || ''
        };
    }

    function matches(audience, [platform, browser]) {
        if (
            audience.platforms.length &&
            audience.platforms.includes(platform) ===
                (audience.mode === 'exclude')
        ) {
            return false;
        }
        return !audience.browser || audience.browser === browser;
    }

    function describe(audience) {
        const parts = [];
        if (audience.platforms.length) {
            const names = audience.platforms.map((p) => LABELS[p]).join(', ');
            parts.push(audience.mode === 'exclude' ? `Not ${names}` : names);
        }
        if (audience.browser) {
            parts.push(LABELS[audience.browser]);
        }
        return parts.join(' · ') || 'Everyone';
    }

    function describeVisitors(visitors) {
        const platformsFor = (browser) =>
            visitors.filter(([, b]) => b === browser).map(([p]) => p);
        const [first, second] = BROWSERS.map(([browser]) =>
            platformsFor(browser)
        );
        if (
            first.join() === second.join() &&
            visitors.length < VISITORS.length
        ) {
            return `${first.map((p) => LABELS[p]).join(', ')} (any browser)`;
        }
        return BROWSERS.map(([browser, browserLabel]) => {
            const platforms = visitors
                .filter(([, b]) => b === browser)
                .map(([p]) => p);
            if (!platforms.length) {
                return null;
            }
            const names =
                platforms.length === PLATFORMS.length
                    ? 'all platforms'
                    : platforms.map((p) => LABELS[p]).join(', ');
            return `${browserLabel} on ${names}`;
        })
            .filter(Boolean)
            .join('; ');
    }

    // The visitor who sees version `index`: matches it and no earlier version.
    function visitorFor(audiences, index) {
        return VISITORS.find(
            (visitor) =>
                matches(audiences[index], visitor) &&
                !audiences.slice(0, index).some((a) => matches(a, visitor))
        );
    }

    // The largest group of uncovered visitors that one audience describes exactly, so each new
    // version gets explicit conditions; adding again picks up whoever is still left.
    function complementAudience(audiences) {
        const isMissing = (visitor) =>
            !audiences.some((a) => matches(a, visitor));
        let best = null;
        let bestSize = 0;
        for (let mask = 1; mask < 1 << PLATFORMS.length; mask++) {
            const platforms = PLATFORMS.map(([p]) => p).filter(
                (_, i) => mask & (1 << i)
            );
            for (const [browser] of [['', ''], ...BROWSERS]) {
                const candidate = {
                    mode: 'include',
                    platforms:
                        platforms.length === PLATFORMS.length ? [] : platforms,
                    browser
                };
                const reached = VISITORS.filter((v) => matches(candidate, v));
                if (reached.every(isMissing) && reached.length > bestSize) {
                    best = candidate;
                    bestSize = reached.length;
                }
            }
        }
        if (best && best.platforms.length > PLATFORMS.length / 2) {
            best = {
                ...best,
                mode: 'exclude',
                platforms: PLATFORMS.map(([p]) => p).filter(
                    (p) => !best.platforms.includes(p)
                )
            };
        }
        return best;
    }

    function applyAudience(child, audience) {
        const mode = child.querySelector(
            'select[name$="-audience-platform_mode"]'
        );
        if (mode) {
            mode.value = audience.mode;
        }
        child
            .querySelectorAll('input[name$="-audience-platforms"]')
            .forEach((input) => {
                input.checked = audience.platforms.includes(input.value);
            });
        const browser = child.querySelector(
            'select[name$="-audience-browser"]'
        );
        if (browser) {
            browser.value = audience.browser;
        }
    }

    // For each version, the first earlier version it shares visitors with, and who they are.
    function findOverlaps(audiences) {
        return audiences.map((audience, i) => {
            for (let j = 0; j < i; j++) {
                const shared = VISITORS.filter(
                    (v) => matches(audience, v) && matches(audiences[j], v)
                );
                if (shared.length) {
                    return { with: j, shared };
                }
            }
            return null;
        });
    }

    // The preview's audience menu: a hamburger button listing every mode, driving Wagtail's hidden select.
    // Selects a preview mode, adding it to Wagtail's hidden select first if the page doesn't list it.
    function selectPreviewMode(value, label) {
        const select = document.querySelector('select[name="preview_mode"]');
        if (!select) {
            return;
        }
        if (![...select.options].some((o) => o.value === value)) {
            select.add(new Option(label, value));
        }
        if (select.value !== value) {
            select.value = value;
            select.dispatchEvent(new Event('change', { bubbles: true }));
        }
    }

    // "Custom audience": a platform and a browser select that preview any single visitor.
    function buildAudienceBuilder(list) {
        if (list.querySelector('.audience-builder')) {
            return;
        }
        const builder = document.createElement('div');
        builder.className = 'audience-builder';
        const heading = document.createElement('p');
        heading.className = 'audience-builder__heading';
        heading.textContent = 'Custom audience';
        const control = (name, label, options) => {
            const select = document.createElement('select');
            select.name = name;
            select.setAttribute('aria-label', label);
            options.forEach(([value, text]) =>
                select.add(new Option(text, value))
            );
            return select;
        };
        const platform = control(
            'audience_builder_platform',
            'Platform',
            PLATFORMS
        );
        const browser = control(
            'audience_builder_browser',
            'Browser',
            BROWSERS
        );
        const apply = () => {
            const visitor = [platform.value, browser.value];
            selectPreviewMode(
                `aud:${visitor.join('|')}`,
                describeVisitors([visitor])
            );
        };
        platform.addEventListener('change', apply);
        browser.addEventListener('change', apply);
        builder.append(heading, platform, browser);
        list.appendChild(builder);
    }

    // One mode per distinct outcome of the versions in the form (saved or not): visitors who see the
    // same version of every group share a mode. Mirrors audience_preview_modes() in Python.
    function formModes() {
        const groups = [...document.querySelectorAll('.audience-versions-list')]
            .map((list) => list.audiences)
            .filter(Boolean);
        if (!groups.length) {
            return [];
        }
        const outcomes = new Map();
        VISITORS.forEach((visitor) => {
            const key = groups
                .map((audiences) =>
                    audiences.findIndex((a) => matches(a, visitor))
                )
                .join();
            outcomes.set(key, [...(outcomes.get(key) || []), visitor]);
        });
        return [...outcomes.values()].map((visitors) => [
            `aud:${visitors.map((v) => v.join('|')).join(',')}`,
            describeVisitors(visitors)
        ]);
    }

    // Rebuilds the menu's audience list, and Wagtail's hidden select, from the form.
    function refreshModes(menu, select) {
        const modes = formModes();
        const keep = new Set(['', select.value, ...modes.map(([v]) => v)]);
        [...select.options]
            .filter((o) => !keep.has(o.value))
            .forEach((o) => o.remove());
        modes.forEach(([value, label]) => {
            if (![...select.options].some((o) => o.value === value)) {
                select.add(new Option(label, value));
            }
        });
        const list = menu.querySelector('[data-audience-menu-list]');
        list.querySelectorAll('.audience-menu__item').forEach((item) => {
            if (item.dataset.mode) {
                item.remove();
            }
        });
        const builder = list.querySelector('.audience-builder');
        modes.forEach(([value, label]) => {
            const item = document.createElement('button');
            item.type = 'button';
            item.className = 'audience-menu__item';
            item.setAttribute('role', 'menuitemradio');
            item.dataset.mode = value;
            item.textContent = label;
            list.insertBefore(item, builder);
        });
    }

    function updateAudienceMenu() {
        const menu = document.querySelector('[data-audience-menu]');
        const select = menu?.querySelector('select[name="preview_mode"]');
        if (!select) {
            return;
        }
        buildAudienceBuilder(menu.querySelector('[data-audience-menu-list]'));
        refreshModes(menu, select);
        const single = select.value.match(/^aud:([^|,]+)\|([^|,]+)$/);
        if (single) {
            menu.querySelector('[name="audience_builder_platform"]').value =
                single[1];
            menu.querySelector('[name="audience_builder_browser"]').value =
                single[2];
        }
        menu.querySelectorAll('.audience-menu__item').forEach((item) => {
            item.setAttribute(
                'aria-checked',
                String(item.dataset.mode === select.value)
            );
        });
        const toggle = menu.querySelector('[data-audience-menu-toggle]');
        toggle.title = `Preview audience: ${select.selectedOptions[0]?.textContent || ''}`;
    }

    function setAudienceMenuOpen(menu, open) {
        menu.querySelector('[data-audience-menu-list]').hidden = !open;
        menu.querySelector('[data-audience-menu-toggle]').setAttribute(
            'aria-expanded',
            String(open)
        );
    }

    document.addEventListener('click', (event) => {
        const menu = document.querySelector('[data-audience-menu]');
        if (!menu) {
            return;
        }
        const toggle = event.target.closest('[data-audience-menu-toggle]');
        const item = event.target.closest('.audience-menu__item');
        if (toggle) {
            updateAudienceMenu();
            setAudienceMenuOpen(
                menu,
                menu.querySelector('[data-audience-menu-list]').hidden
            );
        } else if (item) {
            selectPreviewMode(item.dataset.mode, item.textContent.trim());
            setAudienceMenuOpen(menu, false);
        } else if (!event.target.closest('[data-audience-menu]')) {
            setAudienceMenuOpen(menu, false);
        }
    });

    document.addEventListener('keydown', (event) => {
        const menu = document.querySelector('[data-audience-menu]');
        if (event.key === 'Escape' && menu) {
            setAudienceMenuOpen(menu, false);
        }
    });

    document.addEventListener('change', (event) => {
        if (event.target.matches?.('select[name="preview_mode"]')) {
            updateAudienceMenu();
        }
    });

    function syncPreview(visitor) {
        const select = document.querySelector('select[name="preview_mode"]');
        if (!select || !visitor) {
            return;
        }
        const token = visitor.join('|');
        const option = [...select.options].find(
            (o) =>
                o.value.startsWith('aud:') &&
                o.value.slice(4).split(',').includes(token)
        );
        if (option) {
            selectPreviewMode(option.value, option.textContent);
        } else {
            selectPreviewMode(`aud:${token}`, describeVisitors([visitor]));
        }
    }

    function enhance(list) {
        const container = list.querySelector(
            '[data-streamfield-list-container]'
        );
        if (!container || list.dataset.audienceTabs) {
            return;
        }
        list.dataset.audienceTabs = 'true';

        const coverage = document.createElement('p');
        const tabs = document.createElement('div');
        tabs.className = 'audience-tabs';
        tabs.setAttribute('role', 'tablist');
        list.insertBefore(coverage, container);
        list.insertBefore(tabs, container);

        let active = 0;
        let knownCount = 0;
        let pendingAudience = null;

        const children = () =>
            [...container.children].filter(
                (el) =>
                    !el.matches('button, .c-sf-add-button') &&
                    el.getAttribute('aria-hidden') !== 'true'
            );

        function render(followPreview) {
            const versions = children();
            const added = versions.length > knownCount && knownCount;
            if (added) {
                active = versions.length - 1;
                if (pendingAudience) {
                    applyAudience(versions[active], pendingAudience);
                }
                pendingAudience = null;
            }
            const audiences = versions.map(readAudience);
            const overlaps = findOverlaps(audiences);
            knownCount = versions.length;
            active = Math.min(active, versions.length - 1);

            versions.forEach((el, i) => {
                el.style.display = i === active ? '' : 'none';
            });
            container
                .querySelectorAll(':scope > .c-sf-add-button')
                .forEach((button) => {
                    button.style.display = 'none';
                });

            tabs.replaceChildren(
                ...audiences.map((audience, i) => {
                    const tab = document.createElement('button');
                    tab.type = 'button';
                    tab.className =
                        'audience-tab' +
                        (versions.length === 1 ? ' audience-tab--single' : '');
                    tab.setAttribute('role', 'tab');
                    tab.setAttribute('aria-selected', String(i === active));
                    tab.textContent =
                        describe(audience) +
                        (overlaps[i]
                            ? ` ⚠ overlaps version ${overlaps[i].with + 1}`
                            : '');
                    tab.addEventListener('click', () => {
                        active = i;
                        render(true);
                    });
                    if (versions.length > 1) {
                        const remove = document.createElement('span');
                        remove.className = 'audience-tab__delete';
                        remove.setAttribute('role', 'button');
                        remove.setAttribute(
                            'aria-label',
                            `Delete version: ${describe(audience)}`
                        );
                        remove.textContent = '×';
                        remove.addEventListener('click', (event) => {
                            event.stopPropagation();
                            versions[i]
                                .querySelector(
                                    '[data-streamfield-action="DELETE"]'
                                )
                                ?.click();
                            active = Math.max(0, i - 1);
                            render(true);
                        });
                        tab.appendChild(remove);
                    }
                    return tab;
                })
            );
            const add = document.createElement('button');
            add.type = 'button';
            add.className = 'audience-tab audience-tab--add';
            add.textContent = '+ Add a version for another audience';
            add.addEventListener('click', () => {
                pendingAudience = complementAudience(audiences);
                const inserters = container.querySelectorAll(
                    ':scope > .c-sf-add-button'
                );
                inserters[inserters.length - 1]?.click();
            });
            const missing = VISITORS.filter(
                (visitor) => !audiences.some((a) => matches(a, visitor))
            );
            if (missing.length) {
                tabs.appendChild(add);
            }
            const problems = overlaps
                .map((overlap, i) =>
                    overlap
                        ? `Versions ${overlap.with + 1} and ${i + 1} overlap: ${describeVisitors(overlap.shared)} would see both. Narrow version ${i + 1}.`
                        : null
                )
                .filter(Boolean);
            if (missing.length) {
                problems.push(
                    `Not covered: ${describeVisitors(missing)}. These visitors won't see this block.`
                );
            }
            coverage.className =
                'audience-coverage ' +
                (problems.length
                    ? 'audience-coverage--missing'
                    : 'audience-coverage--ok');
            coverage.textContent = problems.length
                ? problems.join(' ')
                : 'Every audience sees exactly one of these versions.';

            list.audiences = audiences;
            updateAudienceMenu();
            if (followPreview || added) {
                syncPreview(visitorFor(audiences, active));
            }
        }

        new MutationObserver(() => render(false)).observe(container, {
            childList: true
        });
        container.addEventListener('change', () => render(true));
        render(false);
    }

    function scan() {
        document.querySelectorAll('.audience-versions-list').forEach(enhance);
    }

    new MutationObserver(scan).observe(document.documentElement, {
        childList: true,
        subtree: true
    });
    document.addEventListener('DOMContentLoaded', () => {
        scan();
        updateAudienceMenu();
    });
})();
