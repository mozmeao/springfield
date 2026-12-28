/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/**
 * Smart link outcome entrypoint.
 *
 * Opens the Firefox screen a smart link outcome stands for. The server cannot redirect
 * there, so it sends the visitor to the outcome page carrying the call in data-*
 * attributes, and the call is made here. A visitor UITour never answers for keeps the
 * page, whose own content is the fallback.
 */

/**
 * Make the UITour call described by an outcome page's instruction element.
 *
 * Does nothing without an instruction, or when UITour has no such function, which an
 * older Firefox may not.
 */
export function openSmartLinkDestination(instruction) {
    if (!instruction) {
        return;
    }

    const action = instruction.getAttribute('data-uitour-action');
    const argument = instruction.getAttribute('data-uitour-argument');
    const openDestination = Mozilla.UITour[action];

    if (typeof openDestination !== 'function') {
        return;
    }

    // The ping callback runs only where UITour is listening, so everyone else simply
    // keeps the page content.
    Mozilla.UITour.ping(function () {
        openDestination(argument || undefined);
    });
}

function openDestinationOnThisPage() {
    openSmartLinkDestination(document.querySelector('[data-uitour-action]'));
}

/**
 * Open this page's destination, once the page is ready for it.
 *
 * Returns without arming anything for a visitor this call cannot reach, so the page they
 * have is all that happens. Exported so the gate itself can be driven under test.
 */
export function initSmartLink() {
    if (
        typeof document === 'undefined' ||
        typeof window.Mozilla === 'undefined' ||
        typeof window.Mozilla.Client === 'undefined' ||
        typeof window.Mozilla.UITour === 'undefined' ||
        !window.Mozilla.Client.isFirefoxDesktop
    ) {
        return;
    }

    if (document.readyState === 'loading') {
        document.addEventListener(
            'DOMContentLoaded',
            openDestinationOnThisPage,
            false
        );
    } else {
        openDestinationOnThisPage();
    }
}

initSmartLink();
