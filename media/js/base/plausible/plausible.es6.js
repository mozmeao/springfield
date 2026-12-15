/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import { dntEnabled, getConsentCookie, gpcEnabled } from '../consent/utils.es6';

const Plausible = {};

/**
 * Determines if the visitor has opted out of analytics, via GPC, DNT, or by
 * explicitly declining analytics in the consent banner.
 * @returns {Boolean}
 */
Plausible.analyticsDenied = () => {
    if (gpcEnabled() || dntEnabled()) {
        return true;
    }

    const consent = getConsentCookie();
    return !!consent && consent.analytics === false;
};

Plausible.defineQueueStub = () => {
    window.plausible =
        window.plausible ||
        function () {
            (window.plausible.q = window.plausible.q || []).push(arguments);
        };
    window.plausible.init =
        window.plausible.init ||
        function (options) {
            window.plausible.o = options || {};
        };
};

// Vanity URL labels such as mozilla-org or getfirefox-com: letters, digits,
// hyphens and underscores only, up to 50 characters. This rejects values
// like email addresses or URLs, but it is a format check, not an allowlist,
// so any short identifier-shaped value still passes.
const REDIRECT_SOURCE_PATTERN = /^[a-z0-9_-]{1,50}$/i;

/**
 * Builds the custom properties Plausible's tracker merges into each event.
 * @param {String} eventName - the event the tracker is about to send
 * @returns {Object}
 */
Plausible.getCustomProperties = (eventName) => {
    if (eventName !== 'pageview') {
        return {};
    }

    const redirectSource = new URLSearchParams(window.location.search).get(
        'redirect_source'
    );
    return redirectSource && REDIRECT_SOURCE_PATTERN.test(redirectSource)
        ? { redirect_source: redirectSource }
        : {};
};

Plausible.loadScript = () => {
    const html = document.getElementsByTagName('html')[0];
    const domain = html.getAttribute('data-plausible-domain');
    const src = html.getAttribute('data-plausible-src');

    if (!domain || !src) {
        return;
    }

    // The tracker throws if init() is called twice, so do nothing if this
    // bundle already ran on the page.
    if (
        Array.from(document.scripts).some(
            (script) => script.getAttribute('src') === src
        )
    ) {
        return;
    }

    // Post events to the origin the script is served from (our custom domain)
    // rather than the plausible.io default.
    const endpoint = new URL('/api/event', src).href;

    // Read by the per-site pa-<ID>.js tracker. The legacy script.js ignores
    // it and uses the data-domain and data-api attributes below instead, so
    // both must keep the same endpoint.
    window.plausible.init({
        endpoint: endpoint,
        customProperties: Plausible.getCustomProperties
    });

    const script = document.createElement('script');
    script.defer = true;
    script.setAttribute('data-domain', domain);
    script.setAttribute('data-api', endpoint);
    script.src = src;
    document.head.appendChild(script);
};

Plausible.init = () => {
    Plausible.defineQueueStub();

    if (Plausible.analyticsDenied()) {
        return;
    }

    Plausible.loadScript();
};

/**
 * Send a custom event to Plausible. No-ops when Plausible isn't loaded or the visitor has opted out.
 * @param {String} name - the custom event name (e.g. 'product_download')
 * @param {Object} [props] - optional custom properties
 */
Plausible.trackEvent = (name, props) => {
    if (typeof window.plausible !== 'function') {
        return;
    }

    if (Plausible.analyticsDenied()) {
        return;
    }

    if (props) {
        window.plausible(name, { props: props });
    } else {
        window.plausible(name);
    }
};

export default Plausible;
