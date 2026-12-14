/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/* global document, Event, MutationObserver */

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
        return parts.join(' · ') || 'Everyone else';
    }

    function describeVisitors(visitors) {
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
        if (option && select.value !== option.value) {
            select.value = option.value;
            select.dispatchEvent(new Event('change', { bubbles: true }));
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

        const children = () =>
            [...container.children].filter(
                (el) => !el.matches('button, .c-sf-add-button')
            );

        function render(followPreview) {
            const versions = children();
            const audiences = versions.map(readAudience);
            if (versions.length > knownCount && knownCount) {
                active = versions.length - 1;
            }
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
                    const unreachable = !visitorFor(audiences, i);
                    tab.textContent =
                        describe(audience) +
                        (unreachable ? ' (never shown)' : '');
                    tab.addEventListener('click', () => {
                        active = i;
                        render(true);
                    });
                    return tab;
                })
            );
            const add = document.createElement('button');
            add.type = 'button';
            add.className = 'audience-tab audience-tab--add';
            add.textContent = '+ Add a version for another audience';
            add.addEventListener('click', () => {
                const inserters = container.querySelectorAll(
                    ':scope > .c-sf-add-button'
                );
                inserters[inserters.length - 1]?.click();
            });
            tabs.appendChild(add);

            const missing = VISITORS.filter(
                (visitor) => !audiences.some((a) => matches(a, visitor))
            );
            coverage.className =
                'audience-coverage ' +
                (missing.length
                    ? 'audience-coverage--missing'
                    : 'audience-coverage--ok');
            coverage.textContent = missing.length
                ? `Not covered: ${describeVisitors(missing)}. These visitors won't see this block.`
                : 'Every audience sees one of these versions.';

            if (followPreview) {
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
    document.addEventListener('DOMContentLoaded', scan);
})();
