/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

// `springfield/cms/media/forms.py` puts this accept list on the video upload
// form, and no other file input in the admin offers a .webm.
const VIDEO_UPLOAD_INPUT_SELECTOR = 'input[type="file"][accept*=".webm"]';

const STATUS_ATTRIBUTE = 'data-video-optimizer-status';
const PROGRESS_ATTRIBUTE = 'data-video-optimizer-progress';
const STOP_ATTRIBUTE = 'data-video-optimizer-stop';

// Wagtail styles `help-block` as a padded, coloured panel, where a bare `help`
// is the same grey small print as the field's own hint.
const STATUS_SEVERITY_INFO = 'info';
const STATUS_SEVERITY_WARNING = 'warning';
const STATUS_SEVERITY_CRITICAL = 'critical';

const SVG_NAMESPACE = 'http://www.w3.org/2000/svg';

const CONVERSION_STARTED_MESSAGE =
    'Converting this video to a web-ready .webm. Leave this page open.';

const getConversionProgressLabel = (completedFraction) =>
    `${Math.round(completedFraction * 100)}% done`;

const CONVERSION_FINISHED_MESSAGE = 'This video is ready to upload.';

const CONVERSION_STOP_LABEL = 'Stop converting';

const CONVERSION_STOPPED_MESSAGE =
    'This conversion was stopped, so nothing was uploaded. Pick a video file ' +
    'and try again.';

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
    const icon = document.createElementNS(SVG_NAMESPACE, 'svg');
    icon.setAttribute('class', 'icon');
    icon.setAttribute('aria-hidden', 'true');
    // Hidden while there is no message, because Wagtail's `.icon` rule sizes
    // the svg into a visible empty box.
    icon.style.display = 'none';
    icon.appendChild(document.createElementNS(SVG_NAMESPACE, 'use'));
    status.appendChild(icon);
    const messageParagraph = document.createElement('p');
    // An encode can run for a minute, so a screen reader hears it start,
    // finish or fail without the editor moving focus to the panel.
    messageParagraph.setAttribute('aria-live', 'polite');
    // Without this the bottom margin Wagtail's `p` rule gives the paragraph
    // pushes the field below down while the panel holds no message. The
    // `.help-block p:last-child` rule Wagtail ships does not reach the
    // paragraph, because the progress span follows it.
    messageParagraph.style.marginBottom = '0';
    status.appendChild(messageParagraph);
    const progressSpan = document.createElement('span');
    progressSpan.setAttribute(PROGRESS_ATTRIBUTE, '');
    // The percentage sits outside the live region because the encoder reports
    // progress hundreds of times, and each write would queue an announcement.
    // It is a span rather than a second paragraph because
    // `tests/playwright/cms/video-optimizer.spec.js` matches the panel's
    // message as its only `p`.
    status.appendChild(progressSpan);
    fileInput.insertAdjacentElement('afterend', status);
    return status;
}

function setStatusMessage(fileInput, message, severity) {
    const status = getOrCreateStatusElement(fileInput);
    status.className = `help-block help-${severity}`;
    const icon = status.querySelector('svg');
    icon.style.display = '';
    // Wagtail puts this sprite on every admin page, so the ids resolve without
    // the init script shipping any icon of its own.
    icon.querySelector('use').setAttribute(
        'href',
        severity === STATUS_SEVERITY_INFO ? '#icon-help' : '#icon-warning'
    );
    status.querySelector('p').textContent = message;
    // Clearing here keeps the percentage the last encode reached from sitting
    // beside the message that replaced it.
    status.querySelector(`[${PROGRESS_ATTRIBUTE}]`).textContent = '';
}

function setConversionProgress(fileInput, completedFraction) {
    const status = getOrCreateStatusElement(fileInput);
    status.querySelector(`[${PROGRESS_ATTRIBUTE}]`).textContent =
        getConversionProgressLabel(completedFraction);
}

function removeConversionStopButton(fileInput) {
    // The other panel helpers reach it through getOrCreateStatusElement,
    // which would build a panel here only to find no button in it.
    const stopButton =
        fileInput.parentNode &&
        fileInput.parentNode.querySelector(`[${STOP_ATTRIBUTE}]`);
    if (!stopButton) {
        return;
    }
    // Removing the focused button drops focus onto <body>, which sends a
    // keyboard or screen-reader user back to the top of the admin page.
    if (document.activeElement === stopButton) {
        fileInput.focus();
    }
    stopButton.remove();
}

/**
 * Puts a button under the status message that calls stopConversion, in place
 * of the one any earlier conversion left behind.
 */
function addConversionStopButton(fileInput, stopConversion) {
    removeConversionStopButton(fileInput);
    const stopButton = document.createElement('button');
    // A bare button inside the upload form submits it, posting the file the
    // editor picked before the encode could replace it.
    stopButton.type = 'button';
    stopButton.setAttribute(STOP_ATTRIBUTE, '');
    stopButton.className = 'button button-small';
    stopButton.textContent = CONVERSION_STOP_LABEL;
    stopButton.addEventListener('click', stopConversion);
    getOrCreateStatusElement(fileInput).appendChild(stopButton);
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
 * encode, a failure — is written to the status line under the input. That
 * line also holds the button that stops the conversion.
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
    const stopRequest = new AbortController();
    setSubmitButtonDisabled(fileInput, true);
    setStatusMessage(
        fileInput,
        CONVERSION_STARTED_MESSAGE,
        STATUS_SEVERITY_INFO
    );
    addConversionStopButton(fileInput, () => stopRequest.abort());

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
                    setConversionProgress(fileInput, completedFraction);
                }
            },
            onNotice: (message) => {
                smallerEncodeNotice = message;
            },
            signal: stopRequest.signal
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
            // Emptying the region announces nothing, so a conversion that
            // needed no notice says it finished rather than falling silent.
            setStatusMessage(
                fileInput,
                CONVERSION_FINISHED_MESSAGE,
                STATUS_SEVERITY_INFO
            );
        }
    } catch (conversionFailure) {
        if (!isCurrentRun()) {
            return;
        }
        // Submitting the unconverted file would post an .mp4 to an endpoint
        // that only takes WebM, so the editor picks again instead.
        fileInput.value = '';
        // This run's own signal, not the error, tells a stop from a failure.
        // A stop part-way through an encode arrives as mediabunny's
        // cancellation, which the optimizer rewraps as the failure that tells
        // the editor to convert the video by hand.
        if (stopRequest.signal.aborted) {
            setStatusMessage(
                fileInput,
                CONVERSION_STOPPED_MESSAGE,
                STATUS_SEVERITY_INFO
            );
        } else {
            setStatusMessage(
                fileInput,
                getEditorMessage(conversionFailure),
                STATUS_SEVERITY_CRITICAL
            );
        }
    } finally {
        if (isCurrentRun()) {
            removeConversionStopButton(fileInput);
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
    // A screen reader does not announce the first message written into a live
    // region inserted in the same task, so the region goes in the page here.
    // Throwing on an input the observer hands over after it has left the page
    // again would abandon every input queued behind it in the same callback.
    if (fileInput.parentNode) {
        getOrCreateStatusElement(fileInput);
    }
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
