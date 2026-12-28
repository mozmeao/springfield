/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import {
    initSmartLink,
    openSmartLinkDestination
} from '../../../../media/js/cms/smart-link.es6.js';

function makeInstruction(action, argument) {
    const element = document.createElement('div');
    element.setAttribute('data-uitour-action', action);
    element.setAttribute('data-uitour-argument', argument);
    return element;
}

describe('smart-link.es6.js', function () {
    let realUITour;

    beforeEach(function () {
        window.Mozilla = window.Mozilla || {};
        realUITour = window.Mozilla.UITour;
        window.Mozilla.UITour = {
            ping: function (callback) {
                callback();
            },
            openPreferences: function () {}, // eslint-disable-line no-empty-function
            showProtectionReport: function () {} // eslint-disable-line no-empty-function
        };
    });

    afterEach(function () {
        if (typeof realUITour === 'undefined') {
            delete window.Mozilla.UITour;
        } else {
            window.Mozilla.UITour = realUITour;
        }
    });

    it('makes the call the instruction names, with its argument', function () {
        spyOn(window.Mozilla.UITour, 'openPreferences');

        openSmartLinkDestination(makeInstruction('openPreferences', 'privacy'));

        expect(window.Mozilla.UITour.openPreferences).toHaveBeenCalledWith(
            'privacy'
        );
    });

    it('passes no argument when the instruction carries none', function () {
        spyOn(window.Mozilla.UITour, 'showProtectionReport');

        openSmartLinkDestination(makeInstruction('showProtectionReport', ''));

        expect(window.Mozilla.UITour.showProtectionReport).toHaveBeenCalledWith(
            undefined
        );
    });

    it('waits for the UITour handshake before calling', function () {
        let pingCallback;
        window.Mozilla.UITour.ping = function (callback) {
            pingCallback = callback;
        };
        spyOn(window.Mozilla.UITour, 'openPreferences');

        openSmartLinkDestination(makeInstruction('openPreferences', 'general'));
        expect(window.Mozilla.UITour.openPreferences).not.toHaveBeenCalled();

        pingCallback();
        expect(window.Mozilla.UITour.openPreferences).toHaveBeenCalledWith(
            'general'
        );
    });

    it('does nothing without an instruction', function () {
        spyOn(window.Mozilla.UITour, 'ping');

        openSmartLinkDestination(null);

        expect(window.Mozilla.UITour.ping).not.toHaveBeenCalled();
    });

    it('does nothing when UITour has no such function', function () {
        spyOn(window.Mozilla.UITour, 'ping');

        openSmartLinkDestination(makeInstruction('openSesame', ''));

        expect(window.Mozilla.UITour.ping).not.toHaveBeenCalled();
    });
});

describe('smart-link.es6.js startup', function () {
    let instruction;
    let realClient;
    let realUITour;

    function setReadyState(state) {
        Object.defineProperty(document, 'readyState', {
            value: state,
            configurable: true
        });
    }

    function restoreGlobal(name, value) {
        if (typeof value === 'undefined') {
            delete window.Mozilla[name];
        } else {
            window.Mozilla[name] = value;
        }
    }

    beforeEach(function () {
        instruction = makeInstruction('openPreferences', 'privacy');
        document.body.appendChild(instruction);

        window.Mozilla = window.Mozilla || {};
        realClient = window.Mozilla.Client;
        realUITour = window.Mozilla.UITour;

        window.Mozilla.Client = { isFirefoxDesktop: true };
        window.Mozilla.UITour = {
            ping: function (callback) {
                callback();
            },
            openPreferences: function () {} // eslint-disable-line no-empty-function
        };
        spyOn(window.Mozilla.UITour, 'openPreferences');
    });

    afterEach(function () {
        instruction.remove();

        // Put the globals back. Specs run in a random order and share one window, so a
        // stub left behind here is a stripped-down Mozilla.Client for whatever runs next.
        restoreGlobal('Client', realClient);
        restoreGlobal('UITour', realUITour);

        // Drop the override so document.readyState is the real one again.
        delete document.readyState;
    });

    it('opens the destination on a loaded page', function () {
        setReadyState('complete');

        initSmartLink();

        expect(window.Mozilla.UITour.openPreferences).toHaveBeenCalledWith(
            'privacy'
        );
    });

    it('waits for the DOM on a page still loading', function () {
        setReadyState('loading');

        initSmartLink();
        expect(window.Mozilla.UITour.openPreferences).not.toHaveBeenCalled();

        document.dispatchEvent(new Event('DOMContentLoaded'));

        expect(window.Mozilla.UITour.openPreferences).toHaveBeenCalledWith(
            'privacy'
        );
    });

    it('opens nothing outside Firefox for desktop', function () {
        window.Mozilla.Client.isFirefoxDesktop = false;

        initSmartLink();

        expect(window.Mozilla.UITour.openPreferences).not.toHaveBeenCalled();
    });

    it('opens nothing where UITour is absent', function () {
        const uitour = window.Mozilla.UITour;
        delete window.Mozilla.UITour;

        initSmartLink();

        window.Mozilla.UITour = uitour;
        expect(window.Mozilla.UITour.openPreferences).not.toHaveBeenCalled();
    });
});
