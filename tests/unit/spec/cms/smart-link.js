/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import { openSmartLinkDestination } from '../../../../media/js/cms/smart-link.es6.js';

function makeInstruction(action, argument) {
    const element = document.createElement('div');
    element.setAttribute('data-uitour-action', action);
    element.setAttribute('data-uitour-argument', argument);
    return element;
}

describe('smart-link.es6.js', function () {
    beforeEach(function () {
        window.Mozilla = window.Mozilla || {};
        window.Mozilla.UITour = {
            ping: function (callback) {
                callback();
            },
            openPreferences: function () {}, // eslint-disable-line no-empty-function
            showProtectionReport: function () {} // eslint-disable-line no-empty-function
        };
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
