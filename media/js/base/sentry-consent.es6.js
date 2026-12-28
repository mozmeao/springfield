/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import {
    BrowserClient,
    browserApiErrorsIntegration,
    dedupeIntegration,
    defaultStackParser,
    getCurrentScope,
    globalHandlersIntegration,
    httpContextIntegration,
    eventFiltersIntegration,
    makeFetchTransport
} from '@sentry/browser';

import {
    consentRequired,
    dntEnabled,
    getConsentCookie,
    gpcEnabled
} from './consent/utils.es6';

/**
 * Filter out non-useful / non-actionable errors.
 */
const options = {
    ignoreErrors: [
        '$ is not defined',
        'Event `Event` (type=unhandledrejection) captured as promise rejection',
        'NS_ERROR_ABORT', // https://mozilla.sentry.io/share/issue/3a480856d1784ecdb3d8bbd647df0a7b/
        'NS_ERROR_FAILURE', // https://mozilla.sentry.io/share/issue/6361b063ea0d4528ac0ef07e181fbb96/
        'NetworkError when attempting to fetch resource',
        'Non-Error promise rejection captured',
        "Unexpected token '<'",
        'The fetching process for the media resource was aborted by the user agent'
    ]
};

const identifyingNameSnippets = ['forwarded', '-ip', 'remote-', 'via', '-user'];

/**
 * Sentry collects user info (which lets it infer IP addresses), cookies and
 * request data unless told otherwise. Turn those off, and drop headers and
 * query parameters whose names can identify a visitor.
 * https://docs.sentry.io/platforms/javascript/configuration/options/#dataCollection
 */
const dataCollection = {
    userInfo: false,
    cookies: false,
    httpHeaders: {
        request: { deny: identifyingNameSnippets },
        response: { deny: identifyingNameSnippets }
    },
    httpBodies: [],
    urlQueryParams: { deny: identifyingNameSnippets },
    genAI: { inputs: false, outputs: false },
    databaseQueryData: false,
    queues: false,
    graphQL: { document: false, variables: false }
};

const SentryConsent = {
    /**
     * Enable tree shaking of unused Sentry JS integrations.
     * https://docs.sentry.io/platforms/javascript/configuration/tree-shaking/
     */
    initClient: () => {
        // Get Data Source Name (DSN)
        const sentryDsn = document
            .getElementsByTagName('html')[0]
            .getAttribute('data-sentry-dsn');

        const client = new BrowserClient({
            dsn: sentryDsn,
            sampleRate: 0.1,
            dataCollection,
            transport: makeFetchTransport,
            stackParser: defaultStackParser,
            integrations: [
                browserApiErrorsIntegration(),
                dedupeIntegration(),
                globalHandlersIntegration(),
                httpContextIntegration(),
                eventFiltersIntegration(options)
            ],
            beforeSend(event) {
                const values =
                    (event.exception && event.exception.values) || [];
                const mediaAbortedPattern =
                    /fetching process for the media resource was aborted/i;
                if (
                    values.some((text) =>
                        mediaAbortedPattern.test(text.value || '')
                    )
                ) {
                    return null;
                }

                return event;
            }
        });

        getCurrentScope().setClient(client);
        client.init();
    },

    /**
     * Handle 'mozConsentStatus' event.
     * @param {Object} e - Event object.
     */
    handleConsent: (e) => {
        const hasConsent = e.detail.analytics;

        if (hasConsent) {
            SentryConsent.initClient();
            window.removeEventListener(
                'mozConsentStatus',
                SentryConsent.handleEvent,
                false
            );
        }
    },

    /**
     * Initialize data consent for EU/EAA countries.
     */
    init: () => {
        /**
         * If either Global Privacy Control (GPC) or Do Not Track (DNT) are enabled
         * then we do not load Sentry.
         */
        if (gpcEnabled()) {
            return;
        }

        if (dntEnabled()) {
            return;
        }

        // If visitor is in the EU/EAA wait for a consent signal.
        if (consentRequired()) {
            window.addEventListener(
                'mozConsentStatus',
                SentryConsent.handleConsent,
                false
            );
        } else {
            /**
             * Else if outside of EU/EAA, do attribution
             * (unless consent cookie rejects analytics).
             */
            const cookie = getConsentCookie();

            if (cookie && !cookie.analytics) {
                return;
            }

            SentryConsent.initClient();
        }
    }
};

export default SentryConsent;
