/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/* For reference read the Jasmine and Sinon docs
 * Jasmine docs: https://jasmine.github.io/
 * Sinon docs: http://sinonjs.org/docs/
 */

import TrackProductDownload from '../../../../media/js/base/datalayer-productdownload.es6.js';
import Plausible from '../../../../media/js/base/plausible/plausible.es6.js';

describe('TrackProductDownload.isValidDownloadURL', function () {
    it('should recognize downloads.m.o as a valid URL', function () {
        const testDownloadURL = TrackProductDownload.isValidDownloadURL(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=osx&lang=en-US'
        );
        expect(testDownloadURL).toBe(true);
    });
    it('should recognize bouncer stage as a valid URL', function () {
        const testBouncerURL = TrackProductDownload.isValidDownloadURL(
            'https://bouncer-bouncer.stage.mozaws.net/?product=firefox-latest-ssl&os=osx&lang=en-US'
        );
        expect(testBouncerURL).toBe(true);
    });
    it('should recognize bouncer GCP stage as a valid URL', function () {
        const testBouncerURL = TrackProductDownload.isValidDownloadURL(
            'https://stage.download.allizom.org/?product=firefox-latest-ssl&os=osx&lang=en-US'
        );
        expect(testBouncerURL).toBe(true);
    });
    it('should recognize bouncer dev as a valid URL', function () {
        const testBouncerURL = TrackProductDownload.isValidDownloadURL(
            'https://dev.download.allizom.org/?product=firefox-latest-ssl&os=osx&lang=en-US'
        );
        expect(testBouncerURL).toBe(true);
    });
    it('should recognize the App Store as a valid URL', function () {
        const testAppStoreURL = TrackProductDownload.isValidDownloadURL(
            'https://itunes.apple.com/app/firefox-private-safe-browser/id989804926'
        );
        expect(testAppStoreURL).toBe(true);
    });
    it('should recognize the Play Store as a valid URL', function () {
        const testPlayStoreURL = TrackProductDownload.isValidDownloadURL(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox&referrer=utm_source%3Dmozilla%26utm_medium%3DReferral%26utm_campaign%3Dmozilla-org'
        );
        expect(testPlayStoreURL).toBe(true);
    });
    it('should recognize the MS Store as a valid URL', function () {
        const testMsStoreURL = TrackProductDownload.isValidDownloadURL(
            'https://apps.microsoft.com/detail/9nzvdkpmr9rd'
        );
        expect(testMsStoreURL).toBe(true);
    });
    it('should recognize ms-windows-store:// as a valid URL', function () {
        const testMsStoreURL = TrackProductDownload.isValidDownloadURL(
            'ms-windows-store://pdp/?productid=9nzvdkpmr9rd'
        );
        expect(testMsStoreURL).toBe(true);
    });
    it('should recognize a Firefox for Android APK as a valid URL', function () {
        const testApkURL = TrackProductDownload.isValidDownloadURL(
            'https://ftp.mozilla.org/pub/fenix/releases/146.0/android/fenix-146.0-android/fenix-146.0.multi.android-universal.apk'
        );
        expect(testApkURL).toBe(true);
    });
    it('should recognize Xiaomi GetApps as a valid URL', function () {
        expect(
            TrackProductDownload.isValidDownloadURL(
                'https://global.app.mi.com/details?id=org.mozilla.firefox&la=zh_HK'
            )
        ).toBe(true);
    });
    it('should recognize Huawei AppGallery as a valid URL', function () {
        expect(
            TrackProductDownload.isValidDownloadURL(
                'https://appgallery.huawei.com/app/C115133357?locale=zh_CN'
            )
        ).toBe(true);
    });
    it('should not accept a random link to firefox.com as a valid URL', function () {
        const testRandomURL = TrackProductDownload.isValidDownloadURL(
            'https://www.firefox.com/en-US/download/all/'
        );
        expect(testRandomURL).toBe(false);
    });
});

describe('TrackProductDownload.getEventObject', function () {
    it('should insert parameters into the proper place in the event object', function () {
        const testFullEventExpectedObject = {
            event: 'testProduct_download',
            product: 'testProduct',
            platform: 'testPlatform',
            method: 'testMethod',
            release_channel: 'testReleaseChannel',
            download_language: 'testDownloadLanguage'
        };
        const testFullEventObject = TrackProductDownload.getEventObject(
            'testProduct',
            'testPlatform',
            'testMethod',
            'testReleaseChannel',
            'testDownloadLanguage'
        );
        expect(testFullEventObject).toEqual(testFullEventExpectedObject);
    });
    it('should create an event object even if there are no release_channel or download_language parameters', function () {
        const testShortEventExpectedObject = {
            event: 'testProduct_download',
            product: 'testProduct',
            platform: 'testPlatform',
            method: 'testMethod'
        };
        const testShortEventObject = TrackProductDownload.getEventObject(
            'testProduct',
            'testPlatform',
            'testMethod'
        );
        expect(testShortEventObject).toEqual(testShortEventExpectedObject);
    });
});

describe('TrackProductDownload.getEventFromUrl', function () {
    // product
    it('should identify product for Firefox Desktop', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US&_gl=1&234*_ga*ABC'
        );
        expect(testEvent['product']).toBe('firefox');
    });
    it('should identify product for Firefox Desktop partner builds', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=partner-firefox-release-smi-smi-001-latest&os=osx&lang=en-GB'
        );
        expect(testEvent['product']).toBe('firefox');
    });
    it('should identify product for Firefox in the App Store using mz_pr parameter', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/app/firefox-private-safe-browser/id989804926?mz_pr=firefox_mobile'
        );
        expect(testEvent['product']).toBe('firefox_mobile');
    });
    it('should identify product for Firefox in the Play Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox&referrer=utm_source%3Dmozilla%26utm_medium%3DReferral%26utm_campaign%3Dmozilla-org'
        );
        expect(testEvent['product']).toBe('firefox_mobile');
    });
    it('should identify product for Focus in the App Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/{country}/app/firefox-focus-privacy-browser/id1055677337?mz_pr=focus'
        );
        expect(testEvent['product']).toBe('focus');
    });
    it('should identify product for Focus in the Play Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.focus'
        );
        expect(testEvent['product']).toBe('focus');
    });
    it('should identify product for Klar in the App Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/{country}/app/klar-by-firefox/id1073435754?mz_pr=klar'
        );
        expect(testEvent['product']).toBe('klar');
    });
    it('should identify product for Klar in the Play Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.klar'
        );
        expect(testEvent['product']).toBe('klar');
    });
    it('should identify product as unrecognized if App Store link is not found', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/us/app/49th-parallel-coffee-roasters/id1567407403'
        );
        expect(testEvent['product']).toBe('unrecognized');
    });
    it('should identify product as unrecognized if Play Store link is not found', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=co.tapcart.app.id_rBugj0qbKV'
        );
        expect(testEvent['product']).toBe('unrecognized');
    });
    it('should identify Firefox Android Release in Xiaomi GetApps', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://global.app.mi.com/details?id=org.mozilla.firefox&la=zh_HK'
        );
        expect(testEvent).toEqual({
            event: 'firefox_mobile_download',
            product: 'firefox_mobile',
            platform: 'android',
            method: 'store',
            release_channel: 'release'
        });
    });
    it('should identify Firefox Android Release in Huawei AppGallery', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://appgallery.huawei.com/app/C115133357?locale=zh_CN'
        );
        expect(testEvent).toEqual({
            event: 'firefox_mobile_download',
            product: 'firefox_mobile',
            platform: 'android',
            method: 'store',
            release_channel: 'release'
        });
    });
    // platform
    it('should identify platform for Firefox for Windows', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US&_gl=1&234*_ga*ABC'
        );
        expect(testEvent['platform']).toBe('win64');
    });
    it('should identify platform for Firefox for MacOS', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['platform']).toBe('macos');
    });
    it('should identify platform for Firefox for Linux', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=linux64&lang=en-US'
        );
        expect(testEvent['platform']).toBe('linux64');
    });
    it('should identify platform for msi', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-msi-latest-ssl&os=win64&lang=en-US'
        );
        expect(testEvent['platform']).toBe('win64-msi');
    });
    it('should identify platform for esr msi', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-esr-msi-latest-ssl&os=win64&lang=en-US'
        );
        expect(testEvent['platform']).toBe('win64-msi');
    });
    it('should identify platform for Firefox in the App Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/app/firefox-private-safe-browser/id989804926?mz_pr=firefox_mobile'
        );
        expect(testEvent['platform']).toBe('ios');
    });
    it('should identify platform for Firefox in the Play Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox&referrer=utm_source%3Dmozilla%26utm_medium%3DReferral%26utm_campaign%3Dmozilla-org'
        );
        expect(testEvent['platform']).toBe('android');
    });
    // release channel
    it('should identify release_channel for Firefox Release', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US&_gl=1&234*_ga*ABC'
        );
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify release_channel for Firefox partner builds', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://bouncer-bouncer.stage.mozaws.net/?product=partner-firefox-release-smi-smi-001-latest&os=osx&lang=en-GB&_gl=1&234*_ga*ABC'
        );
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify release_channel for Firefox Beta', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-beta-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('beta');
    });
    it('should identify release_channel for Firefox Dev Edition', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-devedition-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('devedition');
    });
    it('should identify release_channel for Firefox Nightly', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-nightly-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('nightly');
    });
    it('should identify release_channel for Firefox ESR', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-esr-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('esr');
    });
    it('should identify release_channel for Firefox ESR 115', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-esr115-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('esr115');
    });
    it('should identify release_channel for Firefox MSI', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-msi-latest-ssl&os=win64&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify release_channel for Firefox macOS PKG', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-pkg-latest-ssl&os=osx&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('release');
        expect(testEvent['platform']).toBe('macos');
    });
    it('should identify release_channel for Firefox ESR on Windows 64-bit', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-esr-latest-ssl&os=win64&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('esr');
    });
    it('should identify release_channel for Firefox ESR 115 64-bit', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-esr115-latest-ssl&os=win64&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('esr115');
    });
    it('should identify release_channel for Firefox ESR 115 32-bit', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-esr115-latest-ssl&os=win&lang=en-US'
        );
        expect(testEvent['release_channel']).toBe('esr115');
    });
    it('should identify release_channel for Firefox iOS using mz_pr parameter', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/app/firefox-private-safe-browser/id989804926?mz_pr=firefox_mobile'
        );
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify release_channel for Firefox Android Release', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox&referrer=utm_source%3Dmozilla%26utm_medium%3DReferral%26utm_campaign%3Dmozilla-org'
        );
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify release_channel for Firefox Android Beta', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox_beta'
        );
        expect(testEvent['release_channel']).toBe('beta');
    });
    it('should identify release_channel for Firefox Android Nightly', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.fenix'
        );
        expect(testEvent['release_channel']).toBe('nightly');
    });
    // language
    it('should identify en-US for Firefox Desktop', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US&_gl=1&234*_ga*ABC'
        );
        expect(testEvent['download_language']).toBe('en-US');
    });
    it('should identify DE for Firefox Desktop', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=osx&lang=de'
        );
        expect(testEvent['download_language']).toBe('de');
    });
    it('should not identify language for Firefox iOS', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://itunes.apple.com/app/firefox-private-safe-browser/id989804926'
        );
        expect(testEvent['download_language']).toBeFalsy();
    });
    it('should not identify language for Firefox Android', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox&referrer=utm_source%3Dmozilla%26utm_medium%3DReferral%26utm_campaign%3Dmozilla-org'
        );
        expect(testEvent['download_language']).toBeFalsy();
    });
    it('should identify Firefox in the MS Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.microsoft.com/detail/9nzvdkpmr9rd?mode=direct&cid=firefox-home'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('unrecognized');
    });
    it('should identify Firefox Beta in the MS Store', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.microsoft.com/detail/9nzw26frndln?mode=direct&cid=firefox-all&mz_cn=beta'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('beta');
    });
    it('should identify Firefox in the MS Store using ms-windows-store protocol handler', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'ms-windows-store://pdp/?productid=9nzvdkpmr9rd&mz_cn=release'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify Firefox Beta in the MS Store using ms-windows-store protocol handler', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'ms-windows-store://pdp/?productid=9nzw26frndln&mz_cn=beta'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('beta');
    });
    it('should identify Firefox release channel using mz_cn parameter', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.microsoft.com/detail/9nzvdkpmr9rd?mode=direct&cid=firefox-home&mz_cn=release'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify Firefox beta channel using mz_cn parameter', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.microsoft.com/detail/9nzw26frndln?mode=direct&cid=firefox-all&mz_cn=beta'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('beta');
    });
    it('should use unrecognized channel when mz_cn parameter is not present', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.microsoft.com/detail/9nzvdkpmr9rd?mode=direct&cid=firefox-home'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('unrecognized');
    });
    it('should use unrecognized channel when mz_cn parameter has unknown value', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.microsoft.com/detail/9nzvdkpmr9rd?mode=direct&cid=firefox-home&mz_cn=unknown'
        );
        expect(testEvent['product']).toBe('firefox');
        expect(testEvent['platform']).toBe('win');
        expect(testEvent['method']).toBe('store');
        expect(testEvent['release_channel']).toBe('unrecognized');
    });
    it('should identify a Firefox for Android release APK', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://ftp.mozilla.org/pub/fenix/releases/146.0/android/fenix-146.0-android/fenix-146.0.multi.android-universal.apk'
        );
        expect(testEvent['product']).toBe('firefox_mobile');
        expect(testEvent['platform']).toBe('android');
        expect(testEvent['method']).toBe('site');
        expect(testEvent['release_channel']).toBe('release');
    });
    it('should identify a Firefox for Android beta APK', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://ftp.mozilla.org/pub/fenix/releases/146.0b3/android/fenix-146.0b3-android/fenix-146.0b3.multi.android-universal.apk'
        );
        expect(testEvent['release_channel']).toBe('beta');
    });
    it('should identify Mozilla VPN for Android', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://play.google.com/store/apps/details?id=org.mozilla.firefox.vpn&referrer=utm_source%3Dwww.firefox.com%26utm_medium%3Dreferral%26utm_campaign%3Dvpn-landing-page&hl=en'
        );
        expect(testEvent['product']).toBe('vpn');
        expect(testEvent['platform']).toBe('android');
        expect(testEvent['method']).toBe('store');
    });
    it('should identify Mozilla VPN for iOS', function () {
        const testEvent = TrackProductDownload.getEventFromUrl(
            'https://apps.apple.com/us/app/apple-store/id1489407738?pt=373246&ct=vpn-landing-page&mt=8&mz_pr=vpn'
        );
        expect(testEvent['product']).toBe('vpn');
        expect(testEvent['platform']).toBe('ios');
        expect(testEvent['method']).toBe('store');
    });
});

describe('TrackProductDownload.handleLink', function () {
    const download_button = `<a href="https://download.mozilla.org/?product=firefox-latest-ssl&amp;os=win64&amp;lang=en-CA" id="download-button-primary" class="mzp-c-button mzp-t-product c-download-button">Download Now</a>`;

    beforeEach(function () {
        // stub out google tag manager
        window.dataLayer = sinon.stub();
        window.dataLayer.push = sinon.stub();

        document.body.insertAdjacentHTML('beforeend', download_button);
        const downloadButton = document.getElementById(
            'download-button-primary'
        );
        downloadButton.addEventListener(
            'click',
            function (event) {
                event.preventDefault();
                TrackProductDownload.handleLink(event);
            },
            false
        );
    });

    afterEach(function () {
        document.getElementById('download-button-primary').remove();
    });

    it('should call the full chain of functions', function () {
        spyOn(TrackProductDownload, 'handleLink').and.callThrough();
        spyOn(TrackProductDownload, 'sendEventFromURL').and.callThrough();
        spyOn(TrackProductDownload, 'isValidDownloadURL').and.callThrough();
        spyOn(TrackProductDownload, 'getEventObject').and.callThrough();
        spyOn(TrackProductDownload, 'sendEvent').and.callThrough();

        document.getElementById('download-button-primary').click();

        expect(TrackProductDownload.handleLink).toHaveBeenCalled();
        expect(TrackProductDownload.sendEventFromURL).toHaveBeenCalled();
        expect(TrackProductDownload.isValidDownloadURL).toHaveBeenCalled();
        expect(TrackProductDownload.getEventObject).toHaveBeenCalled();
        expect(TrackProductDownload.sendEvent).toHaveBeenCalledWith({
            event: 'firefox_download',
            product: 'firefox',
            platform: 'win64',
            method: 'site',
            release_channel: 'release',
            download_language: 'en-CA'
        });
    });
});

describe('TrackProductDownload.sendPlausibleEvent', function () {
    beforeEach(function () {
        spyOn(Plausible, 'trackEvent');
    });

    it('should forward every dataLayer field except the event name', function () {
        TrackProductDownload.sendPlausibleEvent({
            event: 'firefox_download',
            product: 'firefox',
            platform: 'win64',
            method: 'site',
            release_channel: 'release',
            download_language: 'en-CA'
        });

        expect(Plausible.trackEvent).toHaveBeenCalledWith('product_download', {
            product: 'firefox',
            platform: 'win64',
            method: 'site',
            release_channel: 'release',
            download_language: 'en-CA'
        });
    });

    it('should omit optional props that are not present', function () {
        TrackProductDownload.sendPlausibleEvent({
            event: 'focus_download',
            product: 'focus',
            platform: 'android',
            method: 'store'
        });

        expect(Plausible.trackEvent).toHaveBeenCalledWith('product_download', {
            product: 'focus',
            platform: 'android',
            method: 'store'
        });
    });

    it('should pass through fields it does not know about', function () {
        TrackProductDownload.sendPlausibleEvent({
            event: 'firefox_download',
            product: 'firefox',
            future_field: 'should-be-included'
        });

        expect(Plausible.trackEvent).toHaveBeenCalledWith('product_download', {
            product: 'firefox',
            future_field: 'should-be-included'
        });
    });
});

describe('TrackProductDownload.sendEventFromURL', function () {
    beforeEach(function () {
        window.dataLayer = sinon.stub();
        window.dataLayer.push = sinon.stub();
        spyOn(TrackProductDownload, 'sendEvent').and.callThrough();
        spyOn(TrackProductDownload, 'sendPlausibleEvent').and.callThrough();
        spyOn(Plausible, 'trackEvent');
    });

    it('should fire both the GA4 and Plausible events for a valid URL', function () {
        TrackProductDownload.sendEventFromURL(
            'https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US'
        );

        expect(TrackProductDownload.sendEvent).toHaveBeenCalled();
        expect(TrackProductDownload.sendPlausibleEvent).toHaveBeenCalled();
        expect(Plausible.trackEvent).toHaveBeenCalled();
    });

    it('should not fire any event for an invalid URL', function () {
        TrackProductDownload.sendEventFromURL(
            'https://example.com/not-a-download'
        );

        expect(TrackProductDownload.sendEvent).not.toHaveBeenCalled();
        expect(TrackProductDownload.sendPlausibleEvent).not.toHaveBeenCalled();
        expect(Plausible.trackEvent).not.toHaveBeenCalled();
    });
});

describe('TrackProductDownload partner fields', function () {
    const partnerURL =
        'https://download.mozilla.org/?product=partner-firefox-release-acme-acme-001-latest&os=win64&lang=de';
    const regularURL =
        'https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=de';
    const playStoreURL =
        'https://play.google.com/store/apps/details?id=org.mozilla.firefox';

    function pushedEvents() {
        return window.dataLayer.push.getCalls().map((call) => call.args[0]);
    }

    beforeEach(function () {
        window.dataLayer = sinon.stub();
        window.dataLayer.push = sinon.stub();
        spyOn(Plausible, 'trackEvent');
    });

    afterEach(function () {
        document.documentElement.removeAttribute('data-download-partner');
        document.documentElement.removeAttribute('data-download-partner-mode');
    });

    it('should leave the partner build event unchanged by itself', function () {
        expect(TrackProductDownload.getEventFromUrl(partnerURL)).toEqual({
            event: 'firefox_download',
            product: 'firefox',
            platform: 'win64',
            method: 'site',
            release_channel: 'release',
            download_language: 'de'
        });
    });

    it('should add no partner fields on pages without a partner', function () {
        TrackProductDownload.sendEventFromURL(partnerURL);

        for (const event of pushedEvents()) {
            expect(event.partner).toBeUndefined();
            expect(event.partner_download).toBeUndefined();
            expect(event.partner_mode).toBeUndefined();
        }
        const props = Plausible.trackEvent.calls.mostRecent().args[1];
        expect(props.partner).toBeUndefined();
        expect(props.partner_download).toBeUndefined();
        expect(props.partner_mode).toBeUndefined();
    });

    it('should mark a partner build download as a repack', function () {
        document.documentElement.setAttribute('data-download-partner', 'acme');

        TrackProductDownload.sendEventFromURL(partnerURL);

        expect(pushedEvents()[0]).toEqual(
            jasmine.objectContaining({
                event: 'firefox_download',
                product: 'firefox',
                release_channel: 'release',
                partner: 'acme',
                partner_download: 'repack'
            })
        );
        expect(Plausible.trackEvent).toHaveBeenCalledWith(
            'product_download',
            jasmine.objectContaining({
                partner: 'acme',
                partner_download: 'repack'
            })
        );
    });

    it('should mark regular Firefox and store downloads as a fallback', function () {
        document.documentElement.setAttribute('data-download-partner', 'acme');

        TrackProductDownload.sendEventFromURL(regularURL);
        TrackProductDownload.sendEventFromURL(playStoreURL);

        const events = pushedEvents().filter(
            (event) => event.event !== 'product_download'
        );
        expect(events.map((event) => event.partner_download)).toEqual([
            'fallback',
            'fallback'
        ]);
        expect(events.map((event) => event.partner)).toEqual(['acme', 'acme']);
    });

    it('should record the partner mode on every partner download', function () {
        document.documentElement.setAttribute('data-download-partner', 'acme');
        document.documentElement.setAttribute(
            'data-download-partner-mode',
            'immediate'
        );

        TrackProductDownload.sendEventFromURL(partnerURL);
        TrackProductDownload.sendEventFromURL(regularURL);

        expect(pushedEvents().map((event) => event.partner_mode)).toEqual([
            'immediate',
            'immediate',
            'immediate',
            'immediate'
        ]);
        expect(
            Plausible.trackEvent.calls
                .allArgs()
                .map(([, props]) => props.partner_mode)
        ).toEqual(['immediate', 'immediate']);
    });
});
