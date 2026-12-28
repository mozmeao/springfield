/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import { batch, computed, effect, signal } from '@preact/signals-core';
import TrackProductDownload from '../../base/datalayer-productdownload.es6';
import DownloadAttribution from '../../base/download-attribution/download-attribution.es6';

// State in this module is organized in four layers, and each layer only
// depends on the one above it:
//
//   1. Sources     — the four writable signals on the element. The only things
//                    anything assigns to.
//   2. Provenance  — a small state machine over *how* the current selection
//                    came to be, which is the one piece of state that is not a
//                    function of the choices themselves.
//   3. Derived     — computeds. Every one of them returns a primitive, because
//                    signals-core only skips notifying subscribers when the
//                    recomputed value is `===` the previous one. Returning a
//                    fresh object or a `URL` instance would mark the computed
//                    dirty on every keystroke and rewrite the DOM for nothing.
//   4. Effects     — the only things that touch the DOM. Each reads the
//                    narrowest computed it can so unrelated changes don't wake
//                    it up.
//
// The DOM is a write target, never a source of truth: nothing reads state back
// out of it, and nothing scans it per input event.

// ---------------------------------------------------------------------------
// Data
//
// Everything this module used to hardcode — the availability matrix, every URL,
// and every string of copy — is serialized into the page by
// springfield/firefox/all_form.py, which is the single source of truth for all
// of it. Nothing user-visible is written in this file.
//
// The one URL still built here is the bouncer one, because it is the only one
// that depends on the chosen language, and the language changes without a page
// load. It gets the pieces (`bouncerUrl`, `bouncerChannels`) instead.
// ---------------------------------------------------------------------------

// Set by configure() from the page's #allFormData island (see all-form-init.js),
// or by the tests.
let DATA;
let OS_VALUES;
let RELEASE_VALUES;
let MOBILE_OS;
// The Windows options with a Microsoft Store listing. The MSI builds are for
// corporate IT to deploy and have no store equivalent.
let MICROSOFT_STORE_OS;
// Desktop locales with a build, per release, secondary ESRs included.
let LANGUAGES_BY_RELEASE;
let MESSAGES;

// Safari 15 has no :user-invalid, and matches() throws on it. Without it, any
// invalid field the browser reports gets its message.
const SUPPORTS_USER_INVALID = CSS.supports('selector(:user-invalid)');

function configure(data) {
    DATA = data;
    OS_VALUES = new Set(DATA.osValues);
    RELEASE_VALUES = new Set(Object.keys(DATA.unsupportedPlatformsByRelease));
    MOBILE_OS = new Set(DATA.mobileOS);
    MICROSOFT_STORE_OS = new Set(DATA.microsoftStoreOS);
    LANGUAGES_BY_RELEASE = new Map(
        Object.entries(DATA.languagesByRelease).map(([release, languages]) => [
            release,
            new Set(languages)
        ])
    );
    MESSAGES = DATA.messages;
}

// The only release values this file names directly: the option list is
// specifically about them. Every other release is just a key it passes through.
const RELEASES = {
    STABLE: 'stable',
    ESR: 'esr',
    ESR_NEXT: 'esr-next',
    ESR_115: 'esr-115'
};

// Coarse platform grouping. Most copy and most conditional options care about
// the family rather than the exact build, and the family changes far less often
// than the OS does — `win64` to `win64-msi` leaves it alone — so computeds keyed
// on it stay quiet through more of the form's state space.
const PLATFORM = {
    IOS: 'ios',
    ANDROID: 'android',
    WINDOWS: 'windows',
    MACOS: 'macos',
    LINUX: 'linux'
};

// Coarser again, and only for the two link tables: there is one set of desktop
// release-notes and system-requirements pages, not one per desktop OS. Mirrors
// all_form.get_link_family().
function linkFamily(os) {
    return MOBILE_OS.has(os) ? os : 'desktop';
}

function isMobileOS(os) {
    return MOBILE_OS.has(os);
}

function platformFamily(os) {
    if (!os) return '';
    if (isMobileOS(os)) return os;
    if (os.startsWith('win')) return PLATFORM.WINDOWS;
    if (os.startsWith('osx')) return PLATFORM.MACOS;
    return PLATFORM.LINUX;
}

function isMobileFamily(family) {
    return family === PLATFORM.IOS || family === PLATFORM.ANDROID;
}

/**
 * Whether a release has a build for a platform.
 *
 * An empty platform means nothing has been chosen yet, which is not a conflict —
 * the form is simply incomplete, and `VIEW.EMPTY` covers that case.
 */
function releaseSupportsPlatform(release, platform) {
    if (!platform) return true;
    if (!RELEASE_VALUES.has(release))
        throw new RangeError(`Unknown release: ${release}`);
    if (!OS_VALUES.has(platform))
        throw new RangeError(`Unknown platform: ${platform}`);

    return !DATA.unsupportedPlatformsByRelease[release].includes(platform);
}

function releaseHasLanguage(release, language) {
    return LANGUAGES_BY_RELEASE.get(release)?.has(language) ?? false;
}

// ---------------------------------------------------------------------------
// URL builders
//
// These return strings rather than `URL` objects on purpose: a fresh `URL` is
// never `===` the last one, so holding them in signals would rewrite `link.href`
// on every input event.
// ---------------------------------------------------------------------------

function bouncerOS(os) {
    return os.endsWith('-msi') || os.endsWith('-pkg') ? os.slice(0, -4) : os;
}

function bouncerProduct(os, release, language) {
    const name = ['firefox', DATA.bouncerChannels[release]];
    if (os.endsWith('-pkg')) name.push('pkg');
    if (os.endsWith('-msi')) name.push('msi');
    name.push('latest');
    // Nightly uses a different product name for localized builds.
    if (release === 'nightly' && language !== 'en-US') name.push('l10n');
    name.push('ssl');
    return name.filter(Boolean).join('-');
}

function bouncerLang(os, language) {
    // The macOS build for Japanese has its own locale code.
    return os.startsWith('osx') && language === 'ja' ? 'ja-JP-mac' : language;
}

/**
 * A download.mozilla.org URL, or '' for mobile (installed from a store) and for
 * an unchosen platform.
 *
 * The only URL built rather than looked up, because it is the only one the
 * chosen language reaches.
 */
function downloadURL(os, release, language) {
    if (!os || isMobileOS(os)) return '';

    const url = new URL(DATA.bouncerUrl);
    url.searchParams.set('os', bouncerOS(os));
    url.searchParams.set('product', bouncerProduct(os, release, language));
    url.searchParams.set('lang', bouncerLang(os, language));
    return url.href;
}

/**
 * Look a URL out of one of the {family: {release: url}} tables.
 *
 * A missing entry is a release the platform has no page for, which only happens
 * for pairs the conflict view covers, so '' is the right answer rather than a
 * throw — the link is not on screen to be clicked.
 */
function familyURL(table, os, release) {
    return table[linkFamily(os)]?.[release] ?? '';
}

function releaseNotesURL(os, release) {
    return familyURL(DATA.supportLinks.releaseNotes.urls, os, release);
}

function systemRequirementsURL(os, release) {
    return familyURL(DATA.supportLinks.systemRequirements.urls, os, release);
}

/**
 * What the main download button is for a given selection.
 *
 * One pure function describing the whole button, rather than three imperative
 * writes into three signals. The element wraps each field in its own computed so
 * an OS change that leaves the label alone only rewrites the href.
 *
 * The label and icon are looked up by platform family — they never depend on the
 * exact build. The href does: a store URL for mobile, the bouncer URL otherwise.
 */
function resolvePrimaryAction(os, release, href) {
    const family = isMobileOS(os) ? os : 'desktop';
    const action = DATA.options.primary[family]?.[release];
    if (!action) return { label: '', icon: 'downloads', ctaText: '', href: '' };

    return {
        label: action.label,
        icon: action.icon,
        ctaText: action.ctaText,
        href: isMobileOS(os) ? (DATA.storeUrls[os][release] ?? '') : href
    };
}

// ---------------------------------------------------------------------------
// Provenance
//
// How the current selection came to be. This is the one piece of high-level
// state that genuinely needs a machine: you cannot tell from {os, release}
// alone whether the visitor chose them, a link prefilled them, or UA detection
// guessed them — and that is exactly what decides whether an incompatible
// selection gets announced or absorbed silently. Guessing wrong and then
// scolding someone for a guess we made is the failure mode to avoid.
//
// Compatibility deliberately is *not* modelled here. It is a pure function of
// the choices, so making it a state would mean sending an event on every change
// and keeping a second copy of the truth that can drift. It is a computed.
// ---------------------------------------------------------------------------

const PROVENANCE = {
    PRISTINE: 'pristine', // server defaults, nothing chosen
    DETECTED: 'detected', // UA detection filled it in — never scold
    PREFILLED: 'prefilled', // query params — announce conflicts
    EDITED: 'edited' // the visitor touched a control — announce conflicts
};

const EVENT = {
    PREFILL: 'PREFILL',
    DETECT: 'DETECT',
    EDIT: 'EDIT'
};

const TRANSITIONS = {
    [PROVENANCE.PRISTINE]: {
        [EVENT.PREFILL]: PROVENANCE.PREFILLED,
        [EVENT.DETECT]: PROVENANCE.DETECTED,
        [EVENT.EDIT]: PROVENANCE.EDITED
    },
    [PROVENANCE.PREFILLED]: { [EVENT.EDIT]: PROVENANCE.EDITED },
    [PROVENANCE.DETECTED]: { [EVENT.EDIT]: PROVENANCE.EDITED },
    [PROVENANCE.EDITED]: {}
};

// ---------------------------------------------------------------------------
// Results pane
// ---------------------------------------------------------------------------

const VIEW = {
    EMPTY: 'empty', // nothing chosen yet — prompt, don't scold
    OPTIONS: 'options', // compatible — here are the downloads
    CONFLICT: 'conflict' // incompatible — explain why there are none
};

// Mirrors the OPTION_* constants in all_form.py. These keys are the contract
// with the server-rendered markup: each option element carries its key in
// `data-download-option`, and that is how this file finds the one to adopt.
const DOWNLOAD_OPTION = {
    FALLBACK: 'fallback',
    APT: 'apt',
    ESR_NEXT: 'esr-next',
    PRIMARY: 'primary',
    ESR_115: 'esr-115',
    APK: 'apk',
    MICROSOFT_STORE: 'microsoft-store',
    QR_CODE: 'qr-code'
};

// `or` dividers go between adjacent options that are alternatives to each other.
// Asides sit alongside the whole set and never get one.
const GROUP = { DOWNLOAD: 'download', ASIDE: 'aside' };

const DOWNLOAD_OPTION_GROUPS = {
    [DOWNLOAD_OPTION.FALLBACK]: GROUP.ASIDE,
    [DOWNLOAD_OPTION.APT]: GROUP.DOWNLOAD,
    [DOWNLOAD_OPTION.ESR_NEXT]: GROUP.DOWNLOAD,
    [DOWNLOAD_OPTION.PRIMARY]: GROUP.DOWNLOAD,
    [DOWNLOAD_OPTION.ESR_115]: GROUP.DOWNLOAD,
    [DOWNLOAD_OPTION.APK]: GROUP.DOWNLOAD,
    [DOWNLOAD_OPTION.MICROSOFT_STORE]: GROUP.DOWNLOAD,
    [DOWNLOAD_OPTION.QR_CODE]: GROUP.DOWNLOAD
};

// ---------------------------------------------------------------------------
// Element
// ---------------------------------------------------------------------------

class FirefoxDownloadFormElement extends HTMLElement {
    // ── Layer 1: sources ───────────────────────────────────────────────────

    _os = signal('');
    _release = signal(RELEASES.STABLE);
    _language = signal('en-US');
    _provenance = signal(PROVENANCE.PRISTINE);

    get os() {
        return this._os.value;
    }
    get release() {
        return this._release.value;
    }
    get language() {
        return this._language.value;
    }
    get provenance() {
        return this._provenance.value;
    }

    // ── Layer 2: the provenance machine ────────────────────────────────────

    /**
     * Advance the provenance machine. Events with no transition out of the
     * current state are ignored, so the repeated EDIT events every keystroke
     * produces are a no-op write after the first one and wake nothing up.
     */
    _send(event) {
        const next = TRANSITIONS[this._provenance.value][event];
        if (next) this._provenance.value = next;
    }

    // ── Layer 3: derived state ─────────────────────────────────────────────

    _platformFamily = computed(() => platformFamily(this._os.value));

    _isMobile = computed(() => isMobileFamily(this._platformFamily.value));

    _isCompatible = computed(() =>
        releaseSupportsPlatform(this._release.value, this._os.value)
    );

    // Store apps are multi-locale, so only desktop builds can lack a language.
    _hasLanguage = computed(
        () =>
            this._isMobile.value ||
            releaseHasLanguage(this._release.value, this._language.value)
    );

    _view = computed(() => {
        if (!this._os.value) return VIEW.EMPTY;
        return this._isCompatible.value && this._hasLanguage.value
            ? VIEW.OPTIONS
            : VIEW.CONFLICT;
    });

    _downloadHref = computed(() =>
        downloadURL(this._os.value, this._release.value, this._language.value)
    );

    // Neither of these reads the language, so changing it leaves them alone.
    _releaseNotesHref = computed(() =>
        releaseNotesURL(this._os.value, this._release.value)
    );
    _systemRequirementsHref = computed(() =>
        systemRequirementsURL(this._os.value, this._release.value)
    );

    _primary = computed(() =>
        resolvePrimaryAction(
            this._os.value,
            this._release.value,
            this._downloadHref.value
        )
    );

    _isESR = computed(() => this._release.value === RELEASES.ESR);

    _hasApt = computed(() => this._platformFamily.value === PLATFORM.LINUX);

    // Gated on the server saying a second ESR exists, the same as
    // get_esr_next_download_url() is. Between ESR cycles there is no next
    // version and no option, on either side.
    _hasESRNext = computed(
        () =>
            this._isESR.value &&
            DATA.options.esrNext.available &&
            releaseSupportsPlatform(RELEASES.ESR_NEXT, this._os.value) &&
            releaseHasLanguage(RELEASES.ESR_NEXT, this._language.value)
    );

    // The secondary ESRs have their own locale lists, so offering one in a
    // language it lacks would link to a 404.
    _hasESR115 = computed(
        () =>
            this._isESR.value &&
            releaseSupportsPlatform(RELEASES.ESR_115, this._os.value) &&
            releaseHasLanguage(RELEASES.ESR_115, this._language.value)
    );

    // Keyed on the exact OS rather than the family: the MSI builds are Windows
    // but have no Store listing, and that distinction is the whole point here.
    // Which releases have a listing is not a second list to keep in step —
    // `hrefs` already says, by having an entry or a null.
    _hasMicrosoftStore = computed(
        () =>
            MICROSOFT_STORE_OS.has(this._os.value) &&
            Boolean(DATA.options.microsoftStore.hrefs[this._release.value])
    );

    // Nightly APK URLs contain a build timestamp product details does not carry,
    // so the server serializes `null` for them and there is no option to show.
    _hasApk = computed(
        () =>
            this._os.value === PLATFORM.ANDROID &&
            Boolean(DATA.options.apk.hrefs[this._release.value])
    );

    // Scanning needs a second device, so a visitor already on a phone gets the
    // store buttons alone.
    _qrCode = computed(() =>
        ['android', 'ios'].includes(window.site.platform)
            ? undefined
            : this._qrCodes.get(`${this._os.value} ${this._release.value}`)
    );

    /**
     * Which download options are visible, in render order, as a single string.
     *
     * Being a string is the point: it only changes when the *set* of options
     * changes, so choosing a different language — or any change that leaves the
     * same options on screen — never re-runs the reconciler. What each option
     * says is separate, and lives in the options' own content computeds.
     */
    _structure = computed(() => {
        switch (this._view.value) {
            case VIEW.EMPTY:
                return DOWNLOAD_OPTION.FALLBACK;
            case VIEW.CONFLICT:
                return '';
            default:
                // Same order as all_form.get_download_option_list(), so the
                // server-rendered list and this one agree.
                return [
                    this._hasApt.value && DOWNLOAD_OPTION.APT,
                    this._hasESRNext.value && DOWNLOAD_OPTION.ESR_NEXT,
                    // Leads on a computer, where scanning is the quickest way
                    // to a phone; phones never get it.
                    this._qrCode.value && DOWNLOAD_OPTION.QR_CODE,
                    DOWNLOAD_OPTION.PRIMARY,
                    this._hasESR115.value && DOWNLOAD_OPTION.ESR_115,
                    this._hasMicrosoftStore.value &&
                        DOWNLOAD_OPTION.MICROSOFT_STORE,
                    this._hasApk.value && DOWNLOAD_OPTION.APK
                ]
                    .filter(Boolean)
                    .join(' ');
        }
    });

    // ── Element references, captured once ──────────────────────────────────

    _form;
    _resultsPane;
    _downloadOptionsPane;
    _incompatiblePane;
    _esrTransition;
    /** "os release" -> its QR code figure, inside the dialog. */
    _qrCodes = new Map();
    _supportLinksPane;
    _languageMessage;

    /** Download option key -> its element. Built once; reconciled, never rebuilt. */
    _downloadOptions = new Map();
    /** `or` dividers, cached by the option key they precede. */
    _dividers = new Map();
    /**
     * Release value -> { option, placeholder }, so swapping an unavailable
     * release out of the select is a map lookup rather than a childNodes scan
     * on every input event.
     */
    _releaseOptions = new Map();
    _languageOptions = new Map();

    /** The selects, in DOM order. */
    _fields = [];
    /**
     * Control -> the error message currently rendered for it, so showing an
     * error is idempotent and clearing one knows what to undo.
     */
    _fieldErrors = new Map();

    _disposers = [];

    constructor() {
        super();
        this.attachShadow({ mode: 'open' });
        this.shadowRoot.innerHTML = '<slot></slot>';
        this.shadowRoot.addEventListener('slotchange', this);
    }

    disconnectedCallback() {
        for (const dispose of this._disposers) dispose();
        this._disposers.length = 0;
    }

    /** Register an effect and keep its disposer so teardown is possible. */
    _effect(fn) {
        this._disposers.push(effect(fn));
    }

    handleEvent(event) {
        switch (event.type) {
            case 'slotchange':
                this._handleSlotChange(event);
                break;
            case 'input':
                this._handleInput(event);
                break;
            case 'invalid':
                this._handleInvalid(event);
                break;
            case 'submit':
                event.preventDefault();
                break;
            case 'click':
                this._handleClick(event);
                break;
            case 'osdetected':
                this._handleDetectedOs();
                break;
        }
    }

    // ── Setup ──────────────────────────────────────────────────────────────

    _handleSlotChange() {
        const form = this.querySelector(':scope > form:first-child');
        if (!form) return;

        this._form = form;

        // Seed the machine before anything can rewrite the query string.
        this._seedProvenance();

        batch(() => {
            this._os.value = this._form.elements.os.value;
            this._release.value = this._form.elements.release.value;
            this._language.value = this._form.elements.language.value;
        });

        this._collectElements();
        this._removeNoJSReleaseHint();
        this._collectReleaseOptions();
        this._collectLanguageOptions();
        this._createDownloadOptions();
        this._createSupportLinks();
        this._registerEffects();

        // The site's attribution script ran before these links existed, so a
        // visitor who downloads without editing would otherwise go unattributed.
        DownloadAttribution.applyAttributionDataToLinks();

        this._form.addEventListener('submit', this);
        this._form.addEventListener('input', this);
        this._form.addEventListener('invalid', this, true);
        this._form.addEventListener('click', this);
        this._form.addEventListener('osdetected', this);

        // A link can prefill a release the detected OS lacks, and nothing else
        // would say so until the visitor edits.
        this._report();

        this.shadowRoot.removeEventListener('slotchange', this);
    }

    /**
     * Work out how the form got its current values.
     *
     * Query params win over detection, and the inline detection script in
     * base.html gates itself the same way, so the two agree on which fields the
     * visitor actually asked for.
     */
    _seedProvenance() {
        const params = new URLSearchParams(window.location.search);
        if (
            params.has('os') ||
            params.has('release') ||
            params.has('language')
        ) {
            this._send(EVENT.PREFILL);
        } else if (this._form.dataset.autoDetectedOs) {
            this._send(EVENT.DETECT);
        }
    }

    _collectElements() {
        const { os, release, language } = this._form.elements;
        this._fields = [os, release, language];

        this._resultsPane = this.querySelector('.c-results');
        this._downloadOptionsPane = this._resultsPane.querySelector(
            '.c-download-options'
        );
        this._incompatiblePane = this._resultsPane.querySelector(
            '.c-incompatible-choices'
        );
        // Only rendered while the server knows of a next ESR.
        this._esrTransition =
            this._resultsPane.querySelector('.c-esr-transition');
        for (const figure of document.querySelectorAll(
            '#qr-code-dialog .c-qr-code'
        )) {
            this._qrCodes.set(
                `${figure.dataset.os} ${figure.dataset.release}`,
                figure
            );
        }

        // Server-rendered, and already showing if the page loaded on a store app.
        this._languageMessage = language
            .closest('.fl-field-wrap')
            .querySelector('.c-language-message');
    }

    /**
     * Remove the no-JS release hint.
     */
    _removeNoJSReleaseHint() {
        const hint = this.querySelector('#release-no-js-hint');
        if (!hint) return;

        const control = this._form.elements.release;

        // Preserve the server error message association if it’s present.
        const describedBy = control
            .getAttribute('aria-describedby')
            .split(/\s+/)
            .filter((id) => id !== hint.id)
            .join(' ');

        if (describedBy) control.setAttribute('aria-describedby', describedBy);
        else control.removeAttribute('aria-describedby');

        hint.remove();
    }

    /**
     * Index the release select's options in a single pass.
     *
     * Setting `hidden` on an option element has a number of issues:
     *
     * - Safari doesn’t respect it (unless using customizable select).
     * - Screen readers still seem to count them when presenting the item number
     *   of the current option.
     * - In NVDA + Firefox, the arrow key select navigation (form mode) becomes
     *   completely broken.
     *
     * So instead an unavailable option is swapped out for a comment node that
     * holds its place, and swapped back in when it becomes available again.
     * Holding both nodes here means the swap is a map lookup and a
     * `replaceWith`, instead of re-deriving the pairing from the DOM every time
     * the platform changes.
     */
    _collectReleaseOptions() {
        this._collectOptions(this._form.elements.release, this._releaseOptions);
    }

    /** Same as _collectReleaseOptions, for the languages a release has. */
    _collectLanguageOptions() {
        this._collectOptions(
            this._form.elements.language,
            this._languageOptions
        );
    }

    _collectOptions(select, options) {
        for (const option of select.options) {
            options.set(option.value, {
                option,
                placeholder: new Comment(
                    `${option.value}:${option.textContent}`
                )
            });
        }
    }

    /**
     * Swap unavailable options for their placeholders. A selected one stays,
     * disabled: changing the visitor's choice out from under them hides which
     * field is the problem.
     */
    _filterOptions(options, selected, isAvailable) {
        for (const [value, { option, placeholder }] of options) {
            const available = isAvailable(value);
            if (available || value === selected) {
                if (!option.isConnected) placeholder.replaceWith(option);
                option.disabled = !available;
            } else if (option.isConnected) {
                option.replaceWith(placeholder);
            }
        }
    }

    /**
     * Build every option element once. They are reconciled from here on, never
     * rebuilt, and stay detached until _structure asks for them.
     *
     * Every label, icon, and class comes from DATA.options — the same table
     * all_form.get_download_option_list() renders the result page from, so the
     * list this builds and the list that page shows are the same list.
     */
    _createDownloadOptions() {
        const { apt, esrNext, esr115, apk, microsoftStore } = DATA.options;

        // The server-rendered submit button, which is the whole results pane
        // until we get here: it is the right prompt before anything is chosen and
        // the only working affordance without JS. Kept and treated as one more
        // entry in the list rather than destroyed on upgrade.
        this._downloadOptions.set(
            DOWNLOAD_OPTION.FALLBACK,
            this._downloadOptionsPane.querySelector(
                `[data-download-option="${DOWNLOAD_OPTION.FALLBACK}"]`
            )
        );

        // Hidden until here, since it needs this script to pick which code the
        // dialog shows. The dialog is wired here too: the page's dialog script
        // only finds triggers in the document, and this one is detached
        // whenever the selection has no QR code.
        const qrCodeOption = this._downloadOptionsPane.querySelector(
            `[data-download-option="${DOWNLOAD_OPTION.QR_CODE}"]`
        );
        qrCodeOption.hidden = false;
        this._downloadOptions.set(DOWNLOAD_OPTION.QR_CODE, qrCodeOption);

        const qrCodeDialog = document.getElementById('qr-code-dialog');
        qrCodeOption
            .querySelector('button')
            .addEventListener('click', () => qrCodeDialog.showModal());
        qrCodeDialog
            .querySelector('.fl-dialog-close-button')
            .addEventListener('click', () => qrCodeDialog.close());

        this._downloadOptions.set(
            DOWNLOAD_OPTION.APT,
            this._createDownloadButton({
                name: DOWNLOAD_OPTION.APT,
                label: apt.label,
                ctaText: apt.ctaText,
                href: apt.href,
                icon: apt.icon,
                additionalClasses: apt.classes
            })
        );

        this._downloadOptions.set(
            DOWNLOAD_OPTION.ESR_NEXT,
            this._createDownloadButton({
                name: DOWNLOAD_OPTION.ESR_NEXT,
                label: esrNext.label,
                ctaText: esrNext.ctaText,
                icon: esrNext.icon,
                additionalClasses: esrNext.classes,
                href: () =>
                    downloadURL(
                        this._os.value,
                        RELEASES.ESR_NEXT,
                        this._language.value
                    )
            })
        );

        this._downloadOptions.set(
            DOWNLOAD_OPTION.PRIMARY,
            this._createDownloadButton({
                name: DOWNLOAD_OPTION.PRIMARY,
                additionalClasses: ['button-primary'],
                // Each field gets its own computed, so a change that only moves
                // the href leaves the label's text node untouched.
                label: () => this._primary.value.label,
                ctaText: () => this._primary.value.ctaText,
                icon: () => this._primary.value.icon,
                href: () => this._primary.value.href
            })
        );

        this._downloadOptions.set(
            DOWNLOAD_OPTION.ESR_115,
            this._createDownloadButton({
                name: DOWNLOAD_OPTION.ESR_115,
                label: esr115.label,
                ctaText: esr115.ctaText,
                icon: esr115.icon,
                additionalClasses: esr115.classes,
                href: () =>
                    downloadURL(
                        this._os.value,
                        RELEASES.ESR_115,
                        this._language.value
                    ),
                recommendation: () =>
                    esr115.recommendations[this._platformFamily.value] ?? ''
            })
        );

        this._downloadOptions.set(
            DOWNLOAD_OPTION.APK,
            this._createDownloadButton({
                name: DOWNLOAD_OPTION.APK,
                label: apk.label,
                ctaText: apk.ctaText,
                icon: apk.icon,
                additionalClasses: apk.classes,
                href: () => apk.hrefs[this._release.value] ?? ''
            })
        );

        this._downloadOptions.set(
            DOWNLOAD_OPTION.MICROSOFT_STORE,
            this._createDownloadButton({
                name: DOWNLOAD_OPTION.MICROSOFT_STORE,
                label: microsoftStore.label,
                ctaText: microsoftStore.ctaText,
                icon: microsoftStore.icon,
                additionalClasses: microsoftStore.classes,
                href: () => microsoftStore.hrefs[this._release.value] ?? ''
            })
        );
    }

    /**
     * The support links row. Built here rather than server-rendered for the same
     * reason as the options: it describes one selection, and the form page is
     * where the selection changes.
     */
    _createSupportLinks() {
        const { releaseNotes, systemRequirements, privacy } = DATA.supportLinks;

        this._supportLinksPane = document.createElement('div');
        this._supportLinksPane.classList.add('c-support-links');
        this._supportLinksPane.append(
            this._createSupportLink({
                label: systemRequirements.label,
                href: () => this._systemRequirementsHref.value
            }),
            this._createSupportLink({
                label: releaseNotes.label,
                href: () => this._releaseNotesHref.value
            }),
            this._createSupportLink({
                label: privacy.label,
                href: privacy.url
            })
        );
        this._resultsPane.append(this._supportLinksPane);
    }

    // ── Layer 4: effects ───────────────────────────────────────────────────

    _registerEffects() {
        // Reflect the state machine onto the host, so it is inspectable in
        // devtools and available to CSS. Nothing visual depends on these — the
        // logo follows the release select itself.
        this._effect(() => {
            this.dataset.view = this._view.value;
        });
        this._effect(() => {
            this.dataset.provenance = this._provenance.value;
        });
        this._effect(() => {
            this.dataset.os = this._os.value;
        });
        this._effect(() => {
            this.dataset.release = this._release.value;
        });
        this._effect(() => {
            this.dataset.language = this._language.value;
        });

        // Keep the query string in step with what the visitor chose. Gated on
        // an actual edit: a detected platform is a guess, and writing it to the
        // URL would make the next reload look like a deliberate prefill.
        // Only the three fields change, so campaign params survive for download
        // attribution to read.
        this._effect(() => {
            if (this._provenance.value !== PROVENANCE.EDITED) return;
            const url = new URL(window.location);
            url.searchParams.set('os', this._os.value);
            url.searchParams.set('release', this._release.value);
            url.searchParams.set('language', this._language.value);
            history.replaceState(null, '', url);
        });

        // Which releases the platform can actually offer.
        this._effect(() => {
            const os = this._os.value;
            this._filterOptions(
                this._releaseOptions,
                this._release.value,
                (release) => releaseSupportsPlatform(release, os)
            );
        });

        // Which languages the release has builds in. Store apps skip this: their
        // language select is disabled and hidden.
        this._effect(() => {
            const release = this._release.value;
            const isMobile = this._isMobile.value;
            this._filterOptions(
                this._languageOptions,
                this._language.value,
                (language) => isMobile || releaseHasLanguage(release, language)
            );
        });

        // Mobile builds are multi-locale, so the language choice does not apply.
        this._effect(() => {
            this._form.elements.language.disabled = this._isMobile.value;
            this._languageMessage.classList.toggle(
                'c-message-hidden',
                !this._isMobile.value
            );
        });

        // Compatibility is expressed as a native constraint, so the browser
        // stays the single source of validity and everything downstream —
        // `:user-invalid`, `validationMessage`, submit blocking — comes along
        // for free. Reporting it is a separate, event-driven step: see
        // _report and _handleInvalid.
        this._effect(() => {
            const { os, release } = this._form.elements;
            const message = this._isCompatible.value
                ? ''
                : MESSAGES.releaseUnavailable
                      .replace(
                          '{release}',
                          this._releaseOptions.get(this._release.value).option
                              .textContent
                      )
                      .replace(
                          '{os}',
                          os.namedItem(this._os.value).textContent
                      );
            release.setCustomValidity(message);
        });

        this._effect(() => {
            const message = this._hasLanguage.value
                ? ''
                : MESSAGES.languageUnavailable
                      .replace(
                          '{language}',
                          this._languageOptions.get(this._language.value).option
                              .textContent
                      )
                      .replace(
                          '{release}',
                          this._releaseOptions.get(this._release.value).option
                              .textContent
                      );
            this._form.elements.language.setCustomValidity(message);
        });

        // The server-rendered errors describes the selection the page loaded
        // with. Once the visitor edits, it is stale.
        this._effect(() => {
            if (this._provenance.value !== PROVENANCE.EDITED) return;

            for (const field of ['release', 'language']) {
                const serverError = this.querySelector(
                    `#server-${field}-error`
                );
                if (serverError) {
                    const control = this._form.elements[field];
                    serverError.classList.add('c-message-hidden');
                    control.removeAttribute('aria-describedby');
                    control.removeAttribute('aria-invalid');
                }
            }

            const serverNotification = this.closest('.fl-main').querySelector(
                '.fl-notification-wrapper'
            );
            if (serverNotification) {
                serverNotification.classList.add('c-message-hidden');
            }
        });

        this._effect(() => {
            if (!this._esrTransition) return;
            this._esrTransition.hidden = !(
                this._view.value === VIEW.OPTIONS && this._hasESRNext.value
            );
        });

        this._effect(() => {
            const qrCode = this._qrCode.value;
            for (const figure of this._qrCodes.values()) {
                figure.hidden = figure !== qrCode;
            }
        });

        // The option above the primary one takes its emphasis: the newer ESR
        // during a transition, or the QR code on a computer.
        this._effect(() => {
            const link = this._downloadOptions
                .get(DOWNLOAD_OPTION.PRIMARY)
                ?.querySelector('a');
            if (!link) return;
            const hasQrCode = Boolean(this._qrCode.value);
            const demoted = this._hasESRNext.value || hasQrCode;
            link.classList.toggle('button-primary', !demoted);
            link.classList.toggle('button-secondary', demoted);
            link.classList.toggle('fl-button-small', hasQrCode);
        });

        this._effect(() => {
            const view = this._view.value;
            this._downloadOptionsPane.hidden = view === VIEW.CONFLICT;
            this._supportLinksPane.hidden = view !== VIEW.OPTIONS;
            this._incompatiblePane.hidden = view !== VIEW.CONFLICT;
        });

        // Structure only. Content updates happen in each option's own effects
        // and never reach this far.
        this._effect(() => {
            this._renderDownloadOptions(
                this._structure.value ? this._structure.value.split(' ') : []
            );
        });
    }

    /**
     * Lay out the visible download options in the order _structure declares.
     *
     * Order lives in one place instead of emerging from several effects
     * inserting themselves relative to each other, and dividers fall out of
     * adjacency rather than being tracked as siblings.
     */
    _renderDownloadOptions(keys) {
        const children = [];
        let previousGroup = null;

        for (const key of keys) {
            const group = DOWNLOAD_OPTION_GROUPS[key];
            if (previousGroup === GROUP.DOWNLOAD && group === GROUP.DOWNLOAD) {
                children.push(this._divider(key));
            }
            children.push(this._downloadOptions.get(key));
            previousGroup = group;
        }

        this._downloadOptionsPane.replaceChildren(...children);
    }

    _divider(key) {
        if (!this._dividers.has(key)) {
            const divider = document.createElement('div');
            divider.classList.add('c-or-divider');
            divider.textContent = MESSAGES.divider;
            this._dividers.set(key, divider);
        }
        return this._dividers.get(key);
    }

    // ── Event handlers ─────────────────────────────────────────────────────

    _handleClick(event) {
        if (!event.target.closest('.c-download-option a')) return;

        TrackProductDownload.handleLink(event);
    }

    _handleInput(event) {
        if (!(event.target instanceof HTMLSelectElement)) return;

        batch(() => {
            this._send(EVENT.EDIT);
            this._os.value = this._form.elements.os.value;
            this._release.value = this._form.elements.release.value;
            this._language.value = this._form.elements.language.value;
        });

        this._refreshAttribution();

        // Custom validity has already been synced by the batch above, so the
        // browser's answer is current by the time we ask for it.
        this._report();
    }

    /** The detection script corrected the OS from a late client hint. */
    _handleDetectedOs() {
        if (this._provenance.value === PROVENANCE.EDITED) return;
        this._os.value = this._form.elements.os.value;
        this._refreshAttribution();
    }

    /**
     * Strip the signed attribution pair from every option link, then apply the
     * current one. Options that drop out of the list keep their links for later,
     * and withdrawing consent only cleans up links in the document, so a link
     * coming back could otherwise still carry a revoked pair.
     */
    _refreshAttribution() {
        for (const option of this._downloadOptions.values()) {
            const link = option.querySelector('a[href]');
            if (!link) continue;
            const url = new URL(link.href);
            if (
                !url.searchParams.has('attribution_code') &&
                !url.searchParams.has('attribution_sig')
            )
                continue;
            url.searchParams.delete('attribution_code');
            url.searchParams.delete('attribution_sig');
            link.href = url.href;
        }

        requestAnimationFrame(() => {
            DownloadAttribution.applyAttributionDataToLinks();
        });
    }

    /**
     * Our own constraint reporting.
     *
     * The native bubble is transient — it vanishes on the next interaction and
     * a screen reader gets one shot at it — so _handleInvalid cancels it and we
     * render a message that stays put instead. `checkValidity()` is the right
     * primitive for that: it raises `invalid` for whatever fails and shows no UI
     * of its own.
     *
     * Clearing first, rather than diffing, is deliberate. It restarts the
     * deferred announcement in _setFieldError, which is the whole point of the
     * deferral: while someone is still working through the selects, a message
     * must not be announced into the middle of their next interaction.
     */
    _report() {
        for (const field of this._fields) this._setFieldError(field, '');

        // Only the release and language fields report as you edit. They carry
        // our constraints — what each is available for — and are where the
        // explanation belongs, whichever select produced the conflict. `required`
        // on a field left empty is not something to complain about mid-flow;
        // native submit raises that, and _handleInvalid renders it then.
        this._form.elements.release.checkValidity();
        this._form.elements.language.checkValidity();
    }

    /**
     * Render a validation failure as our own persistent message.
     *
     * Fires for our `checkValidity()` above and for the browser's own pass over
     * the form on submit, so both routes produce the same message.
     */
    _handleInvalid(event) {
        // Suppress the native bubble; we report this ourselves.
        event.preventDefault();

        // Stay quiet about a field nobody has touched yet, unless a link asked
        // for it. `:user-invalid` covers the field the visitor edited directly,
        // and after a submit attempt it covers the whole form. The machine covers
        // the cases `:user-invalid` cannot see: editing one field invalidating
        // another — choosing Linux 32-bit is what makes the release unavailable,
        // and the release select is where that has to be explained — and a
        // prefilled release the detected OS turns out not to have.
        if (
            this._provenance.value !== PROVENANCE.EDITED &&
            this._provenance.value !== PROVENANCE.PREFILLED &&
            SUPPORTS_USER_INVALID &&
            !event.target.matches(':user-invalid')
        )
            return;

        this._setFieldError(event.target, event.target.validationMessage);
    }

    /**
     * Show, update, or clear the error message for a field.
     *
     * The single way a message gets on screen and the single way it comes off,
     * whether the trigger was our own `checkValidity()` or the browser
     * validating the form on submit.
     */
    _setFieldError(control, message) {
        const current = this._fieldErrors.get(control);
        const fieldWrap = control.closest('.fl-field-wrap');

        if (!message) {
            if (!current) return;
            clearTimeout(current.announcement);
            // Fades out rather than cutting away; the field's message row keeps
            // the space either way. The id goes so a new message for this field
            // can take it.
            current.element.removeAttribute('id');
            current.element.classList.add('c-message-hidden');
            fieldWrap.classList.remove('fl-field-error');
            control.removeAttribute('aria-describedby');
            control.removeAttribute('aria-invalid');
            this._fieldErrors.delete(control);
            return;
        }

        if (current) {
            if (current.message !== message) {
                current.text.textContent = message;
                current.message = message;
            }
            return;
        }

        // A server-rendered message is already saying this. Leave it be rather
        // than stacking a second copy underneath it; the clear:server-error
        // effect clears it on the first edit and we render from then on.
        if (
            fieldWrap.querySelector(
                ':is(#server-release-error, #server-language-error):not(.c-message-hidden)'
            )
        )
            return;

        // The new message replaces any error still fading out, so the field
        // only ever has one in its message row. Only errors: the language note
        // is hidden with the same class and stays.
        for (const cleared of fieldWrap.querySelectorAll(
            ':scope > .fl-field-error-message.c-message-hidden'
        )) {
            cleared.remove();
        }

        const element = document.createElement('deferred-alert');
        element.id = `${control.id}-error`;
        element.classList.add('fl-field-error-message');

        // The icon is what marks this as an error without relying on colour,
        // the same as the server-rendered message. The text gets its own
        // element so updating it leaves the icon alone.
        const icon = document.createElement('span');
        icon.classList.add('fl-icon', 'fl-icon-warning');
        icon.setAttribute('aria-hidden', 'true');
        const text = document.createElement('span');
        text.textContent = message;
        element.append(icon, ' ', text);

        // Since the validation is happening as the select element closes, the announcement-space is very busy and we risk our message being clobbered.
        // This is especially bad on iOS.
        // In order to circumvent these issues, we need to debounce the live region announcement.
        // For iOS VoiceOver, we need an extra long delay to avoid clobbering.
        // We can visually display the error immediately, but then wait for a timeout.
        // Safari tends to be quite aggressive with how it caches its accessibility tree, but if we use a shadow root to change the DOM structure, we can force it to invalidate.
        // The explicit columns and inherited gap are for Safari before 16, which has no subgrid.
        const announcement = setTimeout(
            () => {
                element.attachShadow({ mode: 'open' });
                element.shadowRoot.innerHTML =
                    '<div role=alert style="display: grid; grid-template-columns: auto 1fr; grid-template-columns: subgrid; column-gap: inherit; grid-column: span 2;"><slot></slot></div>';
            },
            !window.Mozilla?.Client?.isMobile ? 250 : 1_400
        );

        fieldWrap.classList.add('fl-field-error');
        fieldWrap.append(element);

        this._fieldErrors.set(control, {
            element,
            text,
            message,
            announcement
        });

        control.setAttribute('aria-describedby', element.id);
        control.setAttribute('aria-invalid', 'true');
    }

    // ── Widget factories ───────────────────────────────────────────────────
    //
    // Each accepts either a static string or a function. A function is wrapped
    // in a computed, which is what keeps writes minimal: the computed bails out
    // when it recomputes to the same string, so the effect that writes the DOM
    // never runs.

    _bind(source) {
        return typeof source === 'function'
            ? computed(source)
            : signal(source ?? '');
    }

    /**
     * A download option.
     *
     * The structure matches firefox/all-form/_download-options.html, which the
     * result page renders the same list from, so one set of styles covers both.
     */
    _createDownloadButton({
        name,
        label,
        ctaText,
        href,
        icon,
        recommendation,
        additionalClasses
    } = {}) {
        const element = document.createElement('div');
        element.classList.add('c-download-option');
        element.dataset.downloadOption = name;

        const link = document.createElement('a');
        link.classList.add('download-link', 'fl-button');
        if (additionalClasses) link.classList.add(...additionalClasses);

        // The label lives in its own text node so writing it cannot disturb the
        // icon beside it.
        const text = document.createTextNode('');
        link.append(text);

        const labelSource = this._bind(label);
        this._effect(() => {
            text.data = labelSource.value;
        });

        const hrefSource = this._bind(href);
        this._effect(() => {
            link.href = hrefSource.value;
        });

        const ctaTextSource = this._bind(ctaText);
        this._effect(() => {
            link.dataset.ctaText = ctaTextSource.value;
        });

        this._effect(() => {
            link.dataset.downloadVersion = this.os;
        });

        if (icon) {
            const iconElement = document.createElement('span');
            iconElement.setAttribute('aria-hidden', 'true');
            link.append(iconElement);

            const iconSource = this._bind(icon);
            this._effect(() => {
                iconElement.className = `fl-icon fl-icon-${iconSource.value}`;
            });
        }

        element.append(link);

        if (recommendation) {
            const recommendationElement = document.createElement('p');
            recommendationElement.classList.add('c-recommendation');
            element.append(recommendationElement);

            const recommendationSource = this._bind(recommendation);
            this._effect(() => {
                recommendationElement.textContent = recommendationSource.value;
            });
        }

        return element;
    }

    _createSupportLink({ label, href } = {}) {
        const element = document.createElement('a');

        const labelSource = this._bind(label);
        this._effect(() => {
            element.textContent = labelSource.value;
        });

        const hrefSource = this._bind(href);
        this._effect(() => {
            element.href = hrefSource.value;
        });

        return element;
    }
}

/**
 * Configure the module from the server's data and register the element. Safe
 * to call again, as the tests do with different data: the element is only
 * registered once and reads the latest data.
 */
function init(data) {
    configure(data);
    if (!customElements.get('firefox-download-form')) {
        customElements.define(
            'firefox-download-form',
            FirefoxDownloadFormElement
        );
    }
}

export { downloadURL, init, releaseHasLanguage, releaseSupportsPlatform };
