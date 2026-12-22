/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import Plausible from './plausible/plausible.es6';

const TrackProductDownload = {};
const prodURL = /^https:\/\/download.mozilla.org/;
const stageURL =
    /^https:\/\/(bouncer-bouncer.stage.mozaws.net|stage.download.allizom.org)/;
const devURL = /^https:\/\/dev.download.allizom.org/;
const iTunesURL = /^https:\/\/itunes.apple.com/;
const appStoreURL = /^https:\/\/apps.apple.com/;
const playStoreURL = /^https:\/\/play.google.com/;
// Hosts of MI_STORE_FIREFOX_LINK and HUAWEI_APPGALLERY_FIREFOX_LINK in settings.
const xiaomiStoreURL = /^https:\/\/(global\.)?app\.mi\.com\//;
const huaweiAppGalleryURL = /^https:\/\/appgallery\.huawei\.com\//;
const msStoreUrl = /^https:\/\/apps.microsoft.com/;
const msStoreUrl2 = /^ms-windows-store:\/\/pdp\//;
// Captures the version directory, e.g. 146.0 or 146.0b3.
const fenixApkURL =
    /^https:\/\/(?:ftp|archive)\.mozilla\.org\/pub\/fenix\/releases\/([^/]+)\/.+\.apk$/;

if (typeof window.dataLayer === 'undefined') {
    window.dataLayer = [];
}

/**
 * Validate we got a link to an expected download source
 * @param {URL}
 * @returns {Boolean}
 */
TrackProductDownload.isValidDownloadURL = (downloadURL) => {
    if (typeof downloadURL === 'string') {
        if (
            prodURL.test(downloadURL) ||
            stageURL.test(downloadURL) ||
            devURL.test(downloadURL) ||
            iTunesURL.test(downloadURL) ||
            appStoreURL.test(downloadURL) ||
            playStoreURL.test(downloadURL) ||
            xiaomiStoreURL.test(downloadURL) ||
            huaweiAppGalleryURL.test(downloadURL) ||
            msStoreUrl.test(downloadURL) ||
            msStoreUrl2.test(downloadURL) ||
            fenixApkURL.test(downloadURL)
        ) {
            return true;
        } else {
            return false;
        }
    } else {
        return false;
    }
};

/**
 * Create the product_download event object
 * @param {string} product
 * @param {string} platform
 * @param {string} method - site or store
 * @param {string} release_channel - optional, we don't get it for ios downloads
 * @param {string} download_language - optional, we don't get it for mobile downloads
 * @returns {Object}
 */
TrackProductDownload.getEventObject = (
    product,
    platform,
    method,
    release_channel = false,
    download_language = false
) => {
    const eventObject = {};
    eventObject['event'] = product + '_download';
    eventObject['product'] = product;
    eventObject['platform'] = platform;
    eventObject['method'] = method;
    if (release_channel) {
        eventObject['release_channel'] = release_channel;
    }
    if (download_language) {
        eventObject['download_language'] = download_language;
    }
    return eventObject;
};

/**
 * Create the product_download event object
 * @param {string} downloadURL
 * @returns {Object}
 */
TrackProductDownload.getEventFromUrl = (downloadURL) => {
    // bail out if we don't have our helper function
    if (typeof window._SearchParams === 'undefined') {
        return false;
    }

    // bail out if the url is not what we expect
    if (!TrackProductDownload.isValidDownloadURL(downloadURL)) {
        return false;
    }

    // separate query string from URL and transform it into an object
    let params;
    if (downloadURL.indexOf('?') > 0) {
        params = window._SearchParams.queryStringToObject(
            downloadURL.split('?')[1]
        );
    } else {
        params = {};
    }

    let eventObject = {};
    if (
        prodURL.test(downloadURL) ||
        stageURL.test(downloadURL) ||
        devURL.test(downloadURL)
    ) {
        // expect the link to have parameters like: ?product=firefox-beta-latest-ssl&os=osx&lang=en-US
        // extract the values we need from the parameters
        const productParam = params.product;
        const productSplit = productParam.split('-');

        // product is first word of product param
        let product = productSplit[0];
        // (except partner builds are labelled as ?product=partner-firefox so class these as regular 'firefox' download events)
        product = product === 'partner' ? 'firefox' : product;

        // platform is `os` param
        let platform = params.os;
        // change platform to macos if it's osx
        platform = platform === 'osx' ? 'macos' : platform;
        // append 'msi' to platform if msi is in the product parameter
        platform =
            productParam.indexOf('msi') !== -1 ? platform + '-msi' : platform;

        // release channel uses second word of product param
        let release = productSplit[1];
        // (except partner builds - where 'partner' is the first word)
        release = productSplit[0] === 'partner' ? 'release' : release;
        // (except for latest, msi, pkg, or sub installer - we update those to say release)
        if (
            release === 'latest' ||
            release === 'stub' ||
            release === 'msi' ||
            release === 'pkg'
        ) {
            release = 'release';
        }

        eventObject = TrackProductDownload.getEventObject(
            product,
            platform,
            'site',
            release,
            params.lang
        );
    } else if (fenixApkURL.test(downloadURL)) {
        const version = downloadURL.match(fenixApkURL)[1];
        eventObject = TrackProductDownload.getEventObject(
            'firefox_mobile',
            'android',
            'site',
            /b\d+$/.test(version) ? 'beta' : 'release'
        );
    } else if (playStoreURL.test(downloadURL)) {
        const idParam = params.id;
        let androidProduct = 'unrecognized';
        let androidRelease = '';

        switch (idParam) {
            case 'org.mozilla.firefox':
                androidProduct = 'firefox_mobile';
                androidRelease = 'release';
                break;
            case 'org.mozilla.fenix':
                androidProduct = 'firefox_mobile';
                androidRelease = 'nightly';
                break;
            case 'org.mozilla.firefox_beta':
                androidProduct = 'firefox_mobile';
                androidRelease = 'beta';
                break;
            case 'org.mozilla.focus':
                androidProduct = 'focus';
                break;
            case 'org.mozilla.klar':
                androidProduct = 'klar';
                break;
            case 'org.mozilla.firefox.vpn':
                androidProduct = 'vpn';
                break;
        }

        eventObject = TrackProductDownload.getEventObject(
            androidProduct,
            'android',
            'store',
            androidRelease
        );
    } else if (
        xiaomiStoreURL.test(downloadURL) ||
        huaweiAppGalleryURL.test(downloadURL)
    ) {
        eventObject = TrackProductDownload.getEventObject(
            'firefox_mobile',
            'android',
            'store',
            'release'
        );
    } else if (appStoreURL.test(downloadURL) || iTunesURL.test(downloadURL)) {
        const iosProduct = params.mz_pr ? params.mz_pr : 'unrecognized';
        eventObject = TrackProductDownload.getEventObject(
            iosProduct,
            'ios',
            'store',
            'release'
        );
    } else if (msStoreUrl.test(downloadURL) || msStoreUrl2.test(downloadURL)) {
        const channel =
            params.mz_cn === 'release' || params.mz_cn === 'beta'
                ? params.mz_cn
                : 'unrecognized';
        eventObject = TrackProductDownload.getEventObject(
            'firefox',
            'win',
            'store',
            channel
        );
    }

    return eventObject;
};

/**
 * Partner fields when `<html>` has `data-download-partner`, otherwise empty.
 * `partner_mode` says whether a missing partner build shows a message first or falls back straight away.
 * @param {String} downloadURL
 * @returns {Object}
 */
TrackProductDownload.getPartnerFields = (downloadURL) => {
    const partner = document.documentElement.getAttribute(
        'data-download-partner'
    );
    if (!partner) {
        return {};
    }
    // A partner's own build has a `partner-` product; anything else is regular Firefox.
    const isRepack = /[?&]product=partner-/.test(downloadURL);
    return {
        partner: partner,
        partner_download: isRepack ? 'repack' : 'fallback',
        partner_mode: document.documentElement.getAttribute(
            'data-download-partner-mode'
        )
    };
};

/**
 * Callback for a click event attached to a link to download.mozilla.org
 * - extracts the href of the link from an event
 * - sends it along for tracking
 * @param {Event}
 */
TrackProductDownload.handleLink = (event) => {
    let el = event.target;
    // If the node isn't a link traverse up
    // but closest is not supported in IE
    // but this code should only run on the app store links because of the images
    // so it's okay to not track IE users going to the App Stores IMHO
    if (el.nodeName !== 'A' && Element.prototype.closest) {
        el = el.closest('a');
    } else if (!Element.prototype.closest) {
        return false;
    }
    const downloadURL = el.href;
    // send to be formatted then tracked
    TrackProductDownload.sendEventFromURL(downloadURL);
};

/**
 * @param {String} -  example: https://download.mozilla.org/?product=firefox-latest-ssl&os=win64&lang=en-US
 */
TrackProductDownload.sendEventFromURL = (downloadURL) => {
    // get event object
    const eventObject = TrackProductDownload.getEventFromUrl(downloadURL);

    if (eventObject) {
        Object.assign(
            eventObject,
            TrackProductDownload.getPartnerFields(downloadURL)
        );
        // only send event for tracking if eventObject is valid (issue 14177)
        // GA4
        TrackProductDownload.sendEvent(eventObject);
        // Plausible
        TrackProductDownload.sendPlausibleEvent(eventObject);
    }
};

/**
 * Sends the formatted download event to Plausible as a 'product_download' custom event.
 * @param {Object} eventObject - product details formatted into a product_download event
 */
TrackProductDownload.sendPlausibleEvent = (eventObject) => {
    try {
        // Forward every field except the GA4 event name as Plausible props.
        const props = Object.assign({}, eventObject);
        delete props.event;

        Plausible.trackEvent('product_download', props);
    } catch (error) {
        // Don't let analytics break the download flow
    }
};

/**
 * Sends an event to the data layer, including various safeguards against unhandled promise rejections
 * @param {Object} - product details formatted into a product_download event
 */
TrackProductDownload.safeSendEventToDataLayer = (eventObject) => {
    // Treating this as the source of mozmeao/springfield#323 and wrapping it in a try/catch
    try {
        const result = window.dataLayer.push(eventObject);
        // Handle if dataLayer.push returns a promise (some GTM configurations do this)
        if (result && typeof result.then === 'function') {
            Promise.resolve(result).catch(() => {
                // Silently handle promise rejections to prevent unhandled rejection errors
            });
        }
    } catch (error) {
        // Handle synchronous errors
    }
};

/**
 * Sends sends the formatted download event to the dataLayer
 * and then passes it to be re-formatted and sent in old style
 * @param {Object} - product details formatted into a product_download event
 */
TrackProductDownload.sendEvent = (eventObject) => {
    TrackProductDownload.safeSendEventToDataLayer(eventObject);
    // we wanted to keep the old event name around for a few months to help with the transition
    // now there are a bunch of dashboards built to use it so it gets to live on forever
    TrackProductDownload.sendOldEvent(eventObject);
};

/**
 * Sends an version of the old product_download event to the data layer
 * @param {Object} - product details formatted into a product_download event
 */
TrackProductDownload.sendOldEvent = (eventObject) => {
    // Treating this as the source of mozmeao/springfield#323 and wrapping it in a try/catch
    try {
        // deep copy of event object
        const oldEventObject = JSON.parse(JSON.stringify(eventObject));
        // replace event name with old event name
        oldEventObject['event'] = 'product_download';
        // add to dataLayer
        TrackProductDownload.safeSendEventToDataLayer(oldEventObject);
    } catch (error) {
        // Handle synchronous errors (JSON.stringify/parse or dataLayer.push errors)
    }
};

export default TrackProductDownload;
