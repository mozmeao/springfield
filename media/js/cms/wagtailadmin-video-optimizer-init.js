/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

// `springfield/cms/media/forms.py` puts this accept list on the video upload
// form, and no other file input in the admin offers a .webm.
const VIDEO_UPLOAD_INPUT_SELECTOR = 'input[type="file"][accept*=".webm"]';

const STATUS_ATTRIBUTE = 'data-video-optimizer-status';

// Wagtail styles `help-block` as a padded, coloured panel, where a bare `help`
// is the same grey small print as the field's own hint.
const STATUS_SEVERITY_INFO = 'info';
const STATUS_SEVERITY_WARNING = 'warning';
const STATUS_SEVERITY_CRITICAL = 'critical';

const SVG_NAMESPACE = 'http://www.w3.org/2000/svg';

const CONVERSION_STARTED_MESSAGE =
    'Converting this video to a web-ready .webm. Leave this page open.';

const getConversionProgressMessage = (completedFraction) =>
    `Converting this video to a web-ready .webm: ${Math.round(
        completedFraction * 100
    )}% done. Leave this page open.`;

const ENCODER_LOAD_FAILURE_MESSAGE =
    'The video converter could not be loaded, so nothing was uploaded. ' +
    'Reload the page and try again.';

const UNEXPECTED_FAILURE_MESSAGE =
    'This video could not be converted, so nothing was uploaded. Reload the ' +
    'page and try again.';

// A bundle that never arrived tells the editor to reload, where a video the
// encoder choked on tells them to convert it by hand.
class EncoderBundleLoadError extends Error {}

const attachedFileInputs = new WeakSet();
const latestRunNumbers = new WeakMap();

let uploadFormWatcher = null;

// Keyed by bundle URL, so attaching to a second upload form waits on the load
// already in flight instead of injecting the script again.
const encoderBundleLoads = new Map();

/**
 * Starts fetching the encoder bundle, which is kept out of the global admin JS
 * because it carries a whole video encoder.
 *
 * The stored promise resolves whether the script loads or fails; callers read
 * `window.springfieldVideoOptimizer` to find out which happened.
 */
function startEncoderBundleLoad() {
    const bundleUrl = window.VIDEO_OPTIMIZER_BUNDLE_URL;
    if (window.springfieldVideoOptimizer || !bundleUrl) {
        return;
    }
    if (encoderBundleLoads.has(bundleUrl)) {
        return;
    }
    encoderBundleLoads.set(
        bundleUrl,
        new Promise((resolve) => {
            const bundleScript = document.createElement('script');
            bundleScript.src = bundleUrl;
            bundleScript.addEventListener('load', resolve);
            // Without this the editor waits on a promise that never settles,
            // leaving the Upload button disabled for good.
            bundleScript.addEventListener('error', resolve);
            document.head.appendChild(bundleScript);
        })
    );
}

async function getVideoOptimizer() {
    const bundleLoad = encoderBundleLoads.get(
        window.VIDEO_OPTIMIZER_BUNDLE_URL
    );
    if (!window.springfieldVideoOptimizer && bundleLoad) {
        await bundleLoad;
    }
    return window.springfieldVideoOptimizer || null;
}

function getEditorMessage(conversionFailure) {
    if (conversionFailure instanceof EncoderBundleLoadError) {
        return conversionFailure.message;
    }
    const { VideoOptimizerError } = window.springfieldVideoOptimizer || {};
    // Only a VideoOptimizerError carries a message written for the editor.
    // Every other error names library internals they cannot act on.
    return VideoOptimizerError &&
        conversionFailure instanceof VideoOptimizerError
        ? conversionFailure.message
        : UNEXPECTED_FAILURE_MESSAGE;
}

function getOrCreateStatusElement(fileInput) {
    const existing = fileInput.parentNode.querySelector(
        `[${STATUS_ATTRIBUTE}]`
    );
    if (existing) {
        return existing;
    }
    const status = document.createElement('div');
    status.setAttribute(STATUS_ATTRIBUTE, '');
    // An encode can run for a minute, so a screen reader needs to hear the
    // progress without the editor moving focus to find it.
    status.setAttribute('aria-live', 'polite');
    const icon = document.createElementNS(SVG_NAMESPACE, 'svg');
    icon.setAttribute('class', 'icon');
    icon.setAttribute('aria-hidden', 'true');
    icon.appendChild(document.createElementNS(SVG_NAMESPACE, 'use'));
    status.appendChild(icon);
    status.appendChild(document.createElement('p'));
    fileInput.insertAdjacentElement('afterend', status);
    return status;
}

function setStatusMessage(fileInput, message, severity) {
    const status = getOrCreateStatusElement(fileInput);
    status.className = `help-block help-${severity}`;
    // Wagtail puts this sprite on every admin page, so the ids resolve without
    // the init script shipping any icon of its own.
    status
        .querySelector('use')
        .setAttribute(
            'href',
            severity === STATUS_SEVERITY_INFO ? '#icon-help' : '#icon-warning'
        );
    status.querySelector('p').textContent = message;
}

// A panel with nothing in it still draws its border and icon, so a conversion
// with nothing to say takes the whole element away.
function clearStatusMessage(fileInput) {
    const status = fileInput.parentNode.querySelector(`[${STATUS_ATTRIBUTE}]`);
    if (status) {
        status.remove();
    }
}

function setSubmitButtonDisabled(fileInput, isDisabled) {
    const uploadForm = fileInput.form;
    const submitButton =
        uploadForm &&
        uploadForm.querySelector('button[type="submit"], input[type="submit"]');
    if (submitButton) {
        submitButton.disabled = isDisabled;
    }
}

function setSelectedFile(fileInput, replacementFile) {
    // Rewriting the input's selection is what makes the converted file reach
    // the server from both upload surfaces. Intercepting FormData would miss
    // the chooser modal, whose upload never passes through one in page script.
    // A DataTransfer list is the only value a file input accepts.
    const selection = new DataTransfer();
    selection.items.add(replacementFile);
    fileInput.files = selection.files;
}

/**
 * Converts the file the editor just picked and puts the result in its place.
 *
 * Anything the editor needs to know — progress, a smaller-than-asked-for
 * encode, a failure — is written to the status line under the input.
 */
async function convertSelectedFile(fileInput) {
    const pickedFile = fileInput.files && fileInput.files[0];
    if (!pickedFile) {
        return;
    }

    const runNumber = (latestRunNumbers.get(fileInput) || 0) + 1;
    latestRunNumbers.set(fileInput, runNumber);
    // A Firefox encode of a nine-second clip takes about 35 seconds, so the
    // editor can pick a second file while the first is still running.
    const isCurrentRun = () => latestRunNumbers.get(fileInput) === runNumber;

    let smallerEncodeNotice = '';
    setSubmitButtonDisabled(fileInput, true);
    setStatusMessage(
        fileInput,
        CONVERSION_STARTED_MESSAGE,
        STATUS_SEVERITY_INFO
    );

    try {
        const videoOptimizer = await getVideoOptimizer();
        if (!isCurrentRun()) {
            return;
        }
        if (!videoOptimizer) {
            throw new EncoderBundleLoadError(ENCODER_LOAD_FAILURE_MESSAGE);
        }

        const webReadyVideo = await videoOptimizer.optimizeVideo(pickedFile, {
            onProgress: (completedFraction) => {
                if (isCurrentRun()) {
                    setStatusMessage(
                        fileInput,
                        getConversionProgressMessage(completedFraction),
                        STATUS_SEVERITY_INFO
                    );
                }
            },
            onNotice: (message) => {
                smallerEncodeNotice = message;
            }
        });
        if (!isCurrentRun()) {
            return;
        }

        // The MIME type is set here rather than read off the blob: a file that
        // needed no encode comes back as the one the editor picked, typed from
        // its .mp4 name by the OS.
        setSelectedFile(
            fileInput,
            new File([webReadyVideo.blob], webReadyVideo.name, {
                type: 'video/webm'
            })
        );
        if (smallerEncodeNotice) {
            setStatusMessage(
                fileInput,
                smallerEncodeNotice,
                STATUS_SEVERITY_WARNING
            );
        } else {
            clearStatusMessage(fileInput);
        }
    } catch (conversionFailure) {
        if (!isCurrentRun()) {
            return;
        }
        // Submitting the unconverted file would post an .mp4 to an endpoint
        // that only takes WebM, so the editor picks again instead.
        fileInput.value = '';
        setStatusMessage(
            fileInput,
            getEditorMessage(conversionFailure),
            STATUS_SEVERITY_CRITICAL
        );
    } finally {
        if (isCurrentRun()) {
            setSubmitButtonDisabled(fileInput, false);
        }
    }
}

/**
 * Converts every video this file input is given from now on, and starts
 * fetching the encoder bundle.
 *
 * Calling it again on the same input changes nothing.
 */
export function attachVideoOptimizer(fileInput) {
    if (attachedFileInputs.has(fileInput)) {
        return;
    }
    attachedFileInputs.add(fileInput);
    startEncoderBundleLoad();
    fileInput.addEventListener('change', () => convertSelectedFile(fileInput));
}

export function attachVideoOptimizerToUploadForms(pageArea = document) {
    pageArea
        .querySelectorAll(VIDEO_UPLOAD_INPUT_SELECTOR)
        .forEach((fileInput) => attachVideoOptimizer(fileInput));
}

/**
 * Attaches to every video upload file input that appears in `pageArea` from
 * now on.
 *
 * The chooser's upload form is fetched from `wagtailmedia:chooser_upload` into
 * a modal after the page has loaded, so a sweep at load time finds no input to
 * attach to. Starting again moves the one watcher to the new area.
 */
export function startWatchingForUploadForms(pageArea) {
    stopWatchingForUploadForms();
    uploadFormWatcher = new MutationObserver((mutations) => {
        mutations.forEach((mutation) => {
            mutation.addedNodes.forEach((addedNode) => {
                // Only an element carries matches(); a text or comment node
                // would throw here and skip the records queued behind it.
                if (addedNode.nodeType !== Node.ELEMENT_NODE) {
                    return;
                }
                // Re-rendering one field puts the input itself in addedNodes.
                if (addedNode.matches(VIDEO_UPLOAD_INPUT_SELECTOR)) {
                    attachVideoOptimizer(addedNode);
                }
                // The chooser's fragment arrives as a subtree, with the input
                // below the node that was added rather than being it.
                attachVideoOptimizerToUploadForms(addedNode);
            });
        });
    });
    uploadFormWatcher.observe(pageArea, { childList: true, subtree: true });
}

export function stopWatchingForUploadForms() {
    if (uploadFormWatcher) {
        uploadFormWatcher.disconnect();
        uploadFormWatcher = null;
    }
}

/**
 * Converts every video the editor picks in this page's admin: the upload forms
 * already rendered, and the chooser modals opened from here on.
 */
export function startVideoUploadOptimization() {
    attachVideoOptimizerToUploadForms();
    startWatchingForUploadForms(document.body);
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startVideoUploadOptimization);
} else {
    startVideoUploadOptimization();
}
