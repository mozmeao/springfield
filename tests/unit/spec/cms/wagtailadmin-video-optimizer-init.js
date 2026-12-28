/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import {
    attachVideoOptimizer,
    attachVideoOptimizerToUploadForms,
    startVideoUploadOptimization,
    startWatchingForUploadForms,
    stopWatchingForUploadForms
} from '../../../../media/js/cms/wagtailadmin-video-optimizer-init';

// The init script injects the bundle once per URL, so each spec that watches an
// injection needs a URL of its own to get one.
const EMPTY_BUNDLE_URL = 'data:text/javascript,';
const OPTIMIZER_INSTALLING_BUNDLE_URL = encodeURI(
    'data:text/javascript,window.springfieldVideoOptimizer = window.videoOptimizerStandIn;'
);
const MISSING_BUNDLE_URL = '/__spec__/no-such-encoder-bundle.js';

const CONVERSION_STARTED_MESSAGE =
    'Converting this video to a web-ready .webm. Leave this page open.';

const ENCODER_LOAD_FAILURE_MESSAGE =
    'The video converter could not be loaded, so nothing was uploaded. ' +
    'Reload the page and try again.';

const CONVERSION_STOPPED_MESSAGE =
    'This conversion was stopped, so nothing was uploaded. Pick a video file ' +
    'and try again.';

// The optimizer reports a failure the editor can act on with this class; every
// other error is one the init script has to write a message for itself.
class VideoOptimizerError extends Error {}

describe('wagtailadmin-video-optimizer-init.js', function () {
    let container;
    let pendingConversions;
    let originalVideoOptimizer;
    let originalBundleUrl;
    let pageWideWatcherAttachedChooser;

    /**
     * Puts the Media add form in the page: a file input whose `accept` list is
     * the one `springfield/cms/media/forms.py` sets, and the Upload button.
     */
    function addVideoUploadFormToPage() {
        const uploadForm = document.createElement('form');
        uploadForm.innerHTML =
            '<input type="file" id="id_file" accept=".webm,.mp4,.mov">' +
            '<button type="submit">Upload</button>';
        container.appendChild(uploadForm);
        return uploadForm;
    }

    /**
     * Builds the video chooser modal, detached, so a spec puts it in the page
     * itself and sees what that does: wagtailmedia serves its upload form as a
     * fragment Wagtail drops into a wrapper, which leaves the file input a
     * descendant of the added node rather than the node.
     */
    function buildVideoChooserModal() {
        const chooserModal = document.createElement('div');
        chooserModal.className = 'modal-content';
        chooserModal.innerHTML =
            '<form>' +
            '<input type="file" id="id_file" accept=".webm,.mp4,.mov">' +
            '<button type="submit">Upload</button>' +
            '</form>';
        return chooserModal;
    }

    /** Builds the image chooser modal, detached, which takes no video. */
    function buildImageChooserModal() {
        const chooserModal = document.createElement('div');
        chooserModal.className = 'modal-content';
        chooserModal.innerHTML =
            '<form>' +
            '<input type="file" id="id_file" accept=".png,.jpg,.gif">' +
            '<button type="submit">Upload</button>' +
            '</form>';
        return chooserModal;
    }

    /** Puts the Images add form in the page, which takes no video. */
    function addImageUploadFormToPage() {
        const uploadForm = document.createElement('form');
        uploadForm.innerHTML =
            '<input type="file" id="id_file" accept=".png,.jpg,.gif">' +
            '<button type="submit">Upload</button>';
        container.appendChild(uploadForm);
        return uploadForm;
    }

    function buildPickedVideoFile(fileName, mimeType) {
        return new File([new Uint8Array([1, 2, 3, 4])], fileName, {
            type: mimeType
        });
    }

    function buildConvertedVideoBlob() {
        return new Blob([new Uint8Array([5, 6, 7])], { type: 'video/webm' });
    }

    function buildVideoOptimizerStandIn() {
        return {
            VideoOptimizerError,
            optimizeVideo: (file, options) =>
                new Promise((resolve, reject) => {
                    // The real optimizer rewraps the cancellation mediabunny
                    // throws, so a stopped conversion reaches the page as a
                    // rejection like any other failure.
                    if (options.signal) {
                        options.signal.addEventListener('abort', () =>
                            reject(
                                new VideoOptimizerError(
                                    'This video could not be converted.'
                                )
                            )
                        );
                    }
                    pendingConversions.push({ file, options, resolve, reject });
                })
        };
    }

    function selectFile(fileInput, pickedFile) {
        const selection = new DataTransfer();
        selection.items.add(pickedFile);
        fileInput.files = selection.files;
        fileInput.dispatchEvent(new Event('change'));
    }

    // Conversions are looked up by the file that started them, so a conversion
    // another spec left running cannot be mistaken for this spec's.
    function getConversionFor(pickedFile) {
        return pendingConversions.find(
            (conversion) => conversion.file === pickedFile
        );
    }

    function getStatusPanel(uploadForm) {
        return uploadForm.querySelector('[data-video-optimizer-status]');
    }

    function getStatusMessage(uploadForm) {
        const status = getStatusPanel(uploadForm);
        return status ? status.querySelector('p').textContent : null;
    }

    function getConversionProgressElement(uploadForm) {
        return uploadForm.querySelector('[data-video-optimizer-progress]');
    }

    function getConversionStopButton(uploadForm) {
        return uploadForm.querySelector('[data-video-optimizer-stop]');
    }

    function getConversionStopButtons(uploadForm) {
        return uploadForm.querySelectorAll('[data-video-optimizer-stop]');
    }

    /** Picks a video, lets its conversion start, then clicks Stop. */
    async function startAndStopConversion(fileInput, pickedFile) {
        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionStopButton(fileInput.form).click();
        await flushPendingWork();
    }

    // A timeout callback runs after every microtask queued so far, so the
    // conversion has reached its next await by the time this resolves.
    const flushPendingWork = () =>
        new Promise((resolve) => window.setTimeout(resolve, 0));

    /** Waits for work that needs the network, such as a script that 404s. */
    async function waitFor(isReady) {
        for (let attempt = 0; attempt < 300; attempt++) {
            if (isReady()) {
                return;
            }
            await flushPendingWork();
        }
    }

    beforeAll(async function () {
        // Loading the module is what wires the admin up, and no spec can make
        // it load a second time, so what it left watching is recorded here —
        // before the first beforeEach disconnects it.
        const chooserModal = buildVideoChooserModal();
        document.body.appendChild(chooserModal);
        await flushPendingWork();

        // Attaching to an input puts the status line under it, so the line
        // appearing in a modal nobody has picked a file in is the watcher's
        // doing.
        pageWideWatcherAttachedChooser = getStatusPanel(chooserModal) !== null;
        chooserModal.remove();
    });

    beforeEach(function () {
        // Importing the module starts a watcher on document.body that would
        // otherwise outlive this file and attach to every later spec's
        // fixtures; each spec here starts one scoped to its own container.
        stopWatchingForUploadForms();
        container = document.createElement('div');
        document.body.appendChild(container);
        pendingConversions = [];
        originalVideoOptimizer = window.springfieldVideoOptimizer;
        originalBundleUrl = window.VIDEO_OPTIMIZER_BUNDLE_URL;
        window.VIDEO_OPTIMIZER_BUNDLE_URL = EMPTY_BUNDLE_URL;
        window.springfieldVideoOptimizer = buildVideoOptimizerStandIn();
    });

    afterEach(function () {
        stopWatchingForUploadForms();
        container.remove();
        window.springfieldVideoOptimizer = originalVideoOptimizer;
        window.VIDEO_OPTIMIZER_BUNDLE_URL = originalBundleUrl;
        delete window.videoOptimizerStandIn;
        [
            EMPTY_BUNDLE_URL,
            OPTIMIZER_INSTALLING_BUNDLE_URL,
            MISSING_BUNDLE_URL
        ].forEach((bundleUrl) => {
            document
                .querySelectorAll(`script[src="${bundleUrl}"]`)
                .forEach((bundleScript) => bundleScript.remove());
        });
    });

    it('replaces the picked file with the converted one', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(fileInput.files.length).toEqual(1);
        expect(fileInput.files[0].name).toEqual('pandas.webm');
        expect(fileInput.files[0].size).toEqual(3);
    });

    it('leaves a conforming webm selection untouched', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.webm', 'video/webm');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).resolve({
            blob: pickedFile,
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(fileInput.files[0].name).toEqual('pandas.webm');
        expect(fileInput.files[0].size).toEqual(pickedFile.size);
    });

    it('gives the replacement the webm MIME type whatever the source carried', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        // The optimizer hands back the picked file itself when the file is
        // already web-ready, and the OS typed that file from its .mp4 name.
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).resolve({
            blob: pickedFile,
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(fileInput.files[0].type).toEqual('video/webm');
    });

    it('shows the editor the failure message and clears the selection on failure', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mov', 'video/mov');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).reject(
            new VideoOptimizerError('This video has no video track in it.')
        );
        await flushPendingWork();

        expect(fileInput.files.length).toEqual(0);
        expect(getStatusMessage(uploadForm)).toEqual(
            'This video has no video track in it.'
        );
        expect(uploadForm.querySelector('button[type="submit"]').disabled).toBe(
            false
        );
    });

    it('writes its own message for a failure the optimizer did not report', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mov', 'video/mov');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).reject(
            new TypeError('reading getPrimaryVideoTrack of undefined')
        );
        await flushPendingWork();

        expect(getStatusMessage(uploadForm)).not.toContain(
            'getPrimaryVideoTrack'
        );
        expect(getStatusMessage(uploadForm)).toContain('nothing was uploaded');
    });

    it('ignores a finished encode once the editor has picked a different file', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const submitButton = uploadForm.querySelector('button');
        const firstFile = buildPickedVideoFile('first.mp4', 'video/mp4');
        const secondFile = buildPickedVideoFile('second.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, firstFile);
        await flushPendingWork();
        selectFile(fileInput, secondFile);
        await flushPendingWork();

        getConversionFor(firstFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'first.webm'
        });
        await flushPendingWork();
        expect(fileInput.files[0].name).toEqual('second.mp4');
        expect(submitButton.disabled).toBe(true);

        getConversionFor(secondFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'second.webm'
        });
        await flushPendingWork();
        expect(fileInput.files[0].name).toEqual('second.webm');
        expect(submitButton.disabled).toBe(false);
    });

    it('keeps the converted file when an abandoned encode fails afterwards', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const firstFile = buildPickedVideoFile('first.mp4', 'video/mp4');
        const secondFile = buildPickedVideoFile('second.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, firstFile);
        await flushPendingWork();
        selectFile(fileInput, secondFile);
        await flushPendingWork();
        getConversionFor(secondFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'second.webm'
        });
        await flushPendingWork();

        getConversionFor(firstFile).reject(
            new VideoOptimizerError('This video has no video track in it.')
        );
        await flushPendingWork();

        expect(fileInput.files.length).toEqual(1);
        expect(fileInput.files[0].name).toEqual('second.webm');
        expect(getStatusMessage(uploadForm)).not.toContain('no video track');
    });

    it('attaches only once when called twice on the same input', function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        // A second change listener cannot be counted through the optimizer: its
        // run would reach the stale check and return before converting.
        const listenerRegistrations = spyOn(
            fileInput,
            'addEventListener'
        ).and.callThrough();

        attachVideoOptimizer(fileInput);
        attachVideoOptimizer(fileInput);

        expect(listenerRegistrations.calls.count()).toEqual(1);
        expect(listenerRegistrations.calls.argsFor(0)[0]).toEqual('change');
    });

    it('leaves a file input that takes no video alone', async function () {
        const uploadForm = addImageUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = new File([new Uint8Array([1])], 'logo.png', {
            type: 'image/png'
        });
        attachVideoOptimizerToUploadForms(container);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeUndefined();
        expect(fileInput.files[0].name).toEqual('logo.png');
        expect(getStatusMessage(uploadForm)).toBeNull();
    });

    it('holds the upload back until the conversion finishes', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const submitButton = uploadForm.querySelector('button');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        expect(submitButton.disabled).toBe(true);

        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(submitButton.disabled).toBe(false);
    });

    it('gives the stop button a type that cannot submit the upload form', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        // A bare button inside the upload form submits it, posting the .mp4
        // the editor picked to an endpoint that only takes WebM.
        expect(getConversionStopButton(uploadForm).type).toEqual('button');
    });

    it('tells the optimizer to stop when the editor clicks the stop button', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        await startAndStopConversion(fileInput, pickedFile);

        expect(getConversionFor(pickedFile).options.signal.aborted).toBe(true);
    });

    it('releases the upload form when the editor stops the conversion', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const submitButton = uploadForm.querySelector('button[type="submit"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        await startAndStopConversion(fileInput, pickedFile);

        expect(submitButton.disabled).toBe(false);
    });

    it('clears the selection when the editor stops the conversion', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        await startAndStopConversion(fileInput, pickedFile);

        expect(fileInput.files.length).toEqual(0);
    });

    it('tells the editor a stopped conversion stopped rather than failed', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        await startAndStopConversion(fileInput, pickedFile);

        expect(getStatusMessage(uploadForm)).toEqual(
            CONVERSION_STOPPED_MESSAGE
        );
        expect(getStatusPanel(uploadForm).className).toEqual(
            'help-block help-info'
        );
    });

    it('keeps one stop button when a second file is picked mid-conversion', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const firstFile = buildPickedVideoFile('first.mp4', 'video/mp4');
        const secondFile = buildPickedVideoFile('second.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, firstFile);
        await flushPendingWork();
        selectFile(fileInput, secondFile);
        await flushPendingWork();

        // The first run leaves its button in the panel for the second to
        // take over, because only the run that owns the status line clears up
        // after itself.
        expect(getConversionStopButtons(uploadForm).length).toEqual(1);
    });

    it('removes the stop button when the editor stops the conversion', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        await startAndStopConversion(fileInput, pickedFile);

        expect(getConversionStopButton(uploadForm)).toBeNull();
    });

    it('moves focus to the file input when the focused stop button is removed', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionStopButton(uploadForm).focus();
        getConversionStopButton(uploadForm).click();
        await flushPendingWork();

        expect(document.activeElement).toBe(fileInput);
    });

    it('removes the stop button once the conversion has finished', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(getConversionStopButton(uploadForm)).toBeNull();
    });

    it('puts the status line in the page before any file is picked', function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');

        attachVideoOptimizer(fileInput);

        expect(getStatusPanel(uploadForm)).not.toBeNull();
        expect(getStatusMessage(uploadForm)).toEqual('');
    });

    it('draws nothing in the status line until the first message', function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');

        attachVideoOptimizer(fileInput);

        expect(getStatusPanel(uploadForm).className).toEqual('');
        expect(
            getStatusPanel(uploadForm).querySelector('svg').style.display
        ).toEqual('none');
    });

    it('keeps the empty status line from pushing the next field down', function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');

        attachVideoOptimizer(fileInput);

        expect(
            getStatusPanel(uploadForm).querySelector('p').style.marginBottom
        ).toEqual('0px');
        expect(getStatusPanel(uploadForm).offsetHeight).toEqual(0);
    });

    it('tells the editor the conversion has started before any progress arrives', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getStatusMessage(uploadForm)).toEqual(
            CONVERSION_STARTED_MESSAGE
        );
    });

    it('announces every change of state to a screen reader', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(
            getStatusPanel(uploadForm)
                .querySelector('p')
                .getAttribute('aria-live')
        ).toEqual('polite');
    });

    it('keeps the percentage out of every live region', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).options.onProgress(0.42);

        expect(
            getConversionProgressElement(uploadForm).closest('[aria-live]')
        ).toBeNull();
    });

    it('shows the editor how far the conversion has got', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        // Rounding alone gives 43 then 42. Flooring and truncating give 42
        // for both fractions, and ceiling gives 43 for both.
        getConversionFor(pickedFile).options.onProgress(0.426);

        expect(getConversionProgressElement(uploadForm).textContent).toEqual(
            '43% done'
        );

        getConversionFor(pickedFile).options.onProgress(0.421);

        expect(getConversionProgressElement(uploadForm).textContent).toEqual(
            '42% done'
        );
    });

    it('leaves the announced message alone while the percentage climbs', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        const conversion = getConversionFor(pickedFile);
        for (let frame = 0; frame <= 200; frame++) {
            conversion.options.onProgress(frame / 200);
        }

        expect(getStatusMessage(uploadForm)).toEqual(
            CONVERSION_STARTED_MESSAGE
        );
        expect(getConversionProgressElement(uploadForm).textContent).toEqual(
            '100% done'
        );
    });

    it('writes every message to one status line', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).options.onProgress(0.25);
        getConversionFor(pickedFile).options.onProgress(0.5);

        expect(
            uploadForm.querySelectorAll('[data-video-optimizer-status]').length
        ).toEqual(1);
        expect(getConversionProgressElement(uploadForm).textContent).toEqual(
            '50% done'
        );
    });

    it('keeps the status panel to a single paragraph', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).options.onProgress(0.42);

        expect(getStatusPanel(uploadForm).querySelectorAll('p').length).toEqual(
            1
        );
    });

    it('drops the percentage once the conversion has finished', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).options.onProgress(1);
        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(getConversionProgressElement(uploadForm).textContent).toEqual(
            ''
        );
    });

    it('starts a second conversion without the first percentage', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const firstFile = buildPickedVideoFile('first.mp4', 'video/mp4');
        const secondFile = buildPickedVideoFile('second.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, firstFile);
        await flushPendingWork();
        getConversionFor(firstFile).options.onProgress(0.75);
        selectFile(fileInput, secondFile);
        await flushPendingWork();

        expect(getConversionProgressElement(uploadForm).textContent).toEqual(
            ''
        );
    });

    it('marks a running conversion as information', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getStatusPanel(uploadForm).className).toEqual(
            'help-block help-info'
        );
        expect(
            getStatusPanel(uploadForm).querySelector('svg').style.display
        ).toEqual('');
        expect(
            getStatusPanel(uploadForm).querySelector('use').getAttribute('href')
        ).toEqual('#icon-help');
    });

    it('marks a smaller encode as a warning the editor should read', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).options.onNotice(
            'It was encoded at 960x540.'
        );
        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(getStatusPanel(uploadForm).className).toEqual(
            'help-block help-warning'
        );
        expect(
            getStatusPanel(uploadForm).querySelector('use').getAttribute('href')
        ).toEqual('#icon-warning');
    });

    it('marks a failure the editor must act on as critical', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mov', 'video/mov');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).reject(
            new VideoOptimizerError('This video has no video track in it.')
        );
        await flushPendingWork();

        expect(getStatusPanel(uploadForm).className).toEqual(
            'help-block help-critical'
        );
    });

    it('tells the editor the video is ready when the conversion needed no notice', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(
            uploadForm.querySelectorAll('[data-video-optimizer-status]').length
        ).toEqual(1);
        expect(getStatusMessage(uploadForm)).toEqual(
            'This video is ready to upload.'
        );
    });

    it('keeps the notice the optimizer sent while the file was converting', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        attachVideoOptimizer(fileInput);

        selectFile(fileInput, pickedFile);
        await flushPendingWork();
        getConversionFor(pickedFile).options.onNotice(
            'It was encoded at 960x540.'
        );
        getConversionFor(pickedFile).resolve({
            blob: buildConvertedVideoBlob(),
            name: 'pandas.webm'
        });
        await flushPendingWork();

        expect(getStatusMessage(uploadForm)).toEqual(
            'It was encoded at 960x540.'
        );
    });

    it('uses an already-present window.springfieldVideoOptimizer without injecting', async function () {
        const uploadForm = addVideoUploadFormToPage();
        attachVideoOptimizerToUploadForms(container);

        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
        expect(
            document.querySelector(`script[src="${EMPTY_BUNDLE_URL}"]`)
        ).toBeNull();
    });

    it('attaches to a file input injected into the page after load', async function () {
        startWatchingForUploadForms(container);
        const chooserModal = buildVideoChooserModal();
        const fileInput = chooserModal.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');

        container.appendChild(chooserModal);
        await flushPendingWork();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    it('attaches to a file input added with no element wrapping it', async function () {
        startWatchingForUploadForms(container);
        const uploadForm = addVideoUploadFormToPage();
        await flushPendingWork();

        // Re-rendering a single field puts the input itself in addedNodes,
        // where it is no descendant of anything the observer was handed.
        uploadForm.querySelector('input[type="file"]').remove();
        const replacedInput = document.createElement('input');
        replacedInput.type = 'file';
        replacedInput.accept = '.webm,.mp4,.mov';
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
        uploadForm.appendChild(replacedInput);
        await flushPendingWork();

        selectFile(replacedInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    it('attaches to an injected input queued behind one with no parent left', async function () {
        startWatchingForUploadForms(container);
        const removedInput = document.createElement('input');
        removedInput.type = 'file';
        removedInput.accept = '.webm,.mp4,.mov';
        const remainingInput = document.createElement('input');
        remainingInput.type = 'file';
        remainingInput.accept = '.webm,.mp4,.mov';
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');

        // Both additions reach the observer in one callback, by which time the
        // first input has no parent, so a throw on it would skip the second.
        container.appendChild(removedInput);
        container.appendChild(remainingInput);
        removedInput.remove();
        await flushPendingWork();

        selectFile(remainingInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    it('attaches to a second chooser opened later', async function () {
        startWatchingForUploadForms(container);
        const firstChooserModal = buildVideoChooserModal();
        container.appendChild(firstChooserModal);
        await flushPendingWork();
        firstChooserModal.remove();

        const secondChooserModal = buildVideoChooserModal();
        const fileInput =
            secondChooserModal.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('ponies.mp4', 'video/mp4');
        container.appendChild(secondChooserModal);
        await flushPendingWork();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    it('does not attach twice when the observer fires repeatedly', async function () {
        startWatchingForUploadForms(container);
        const chooserModal = buildVideoChooserModal();
        const fileInput = chooserModal.querySelector('input[type="file"]');
        // A second change listener cannot be counted through the optimizer: its
        // run would reach the stale check and return before converting.
        const listenerRegistrations = spyOn(
            fileInput,
            'addEventListener'
        ).and.callThrough();

        container.appendChild(chooserModal);
        await flushPendingWork();
        // Moving the modal records a removal and an addition, so the observer
        // is handed an input it has already attached to.
        container.appendChild(chooserModal);
        await flushPendingWork();

        expect(listenerRegistrations.calls.count()).toEqual(1);
        expect(listenerRegistrations.calls.argsFor(0)[0]).toEqual('change');
    });

    it('attaches to a chooser injected behind nodes that are not elements', async function () {
        startWatchingForUploadForms(container);
        const chooserModal = buildVideoChooserModal();
        const fileInput = chooserModal.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');

        // All three additions reach the observer in one callback, so a throw
        // on either of the first two would leave the modal unattached.
        container.appendChild(document.createTextNode('Choose a video'));
        container.appendChild(document.createComment('chooser'));
        container.appendChild(chooserModal);
        await flushPendingWork();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    it('stops attaching to injected forms once watching has stopped', async function () {
        startWatchingForUploadForms(container);
        stopWatchingForUploadForms();
        const chooserModal = buildVideoChooserModal();
        const fileInput = chooserModal.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');

        container.appendChild(chooserModal);
        await flushPendingWork();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeUndefined();
    });

    it('leaves an image chooser injected into the page alone', async function () {
        startWatchingForUploadForms(container);
        const chooserModal = buildImageChooserModal();
        const fileInput = chooserModal.querySelector('input[type="file"]');
        const pickedFile = new File([new Uint8Array([1])], 'logo.png', {
            type: 'image/png'
        });

        container.appendChild(chooserModal);
        await flushPendingWork();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeUndefined();
        expect(fileInput.files[0].name).toEqual('logo.png');
        expect(getStatusMessage(chooserModal)).toBeNull();
    });

    it('leaves an image input added with no element wrapping it alone', async function () {
        startWatchingForUploadForms(container);
        const uploadForm = addImageUploadFormToPage();
        await flushPendingWork();

        uploadForm.querySelector('input[type="file"]').remove();
        const replacedInput = document.createElement('input');
        replacedInput.type = 'file';
        replacedInput.accept = '.png,.jpg,.gif';
        const pickedFile = new File([new Uint8Array([1])], 'logo.png', {
            type: 'image/png'
        });
        uploadForm.appendChild(replacedInput);
        await flushPendingWork();

        selectFile(replacedInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeUndefined();
        expect(getStatusMessage(uploadForm)).toBeNull();
    });

    it('watches the page for choosers from the moment it loads', function () {
        expect(pageWideWatcherAttachedChooser).toBe(true);
    });

    it('converts a video picked in an upload form the page loaded with', async function () {
        const uploadForm = addVideoUploadFormToPage();
        const fileInput = uploadForm.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');

        startVideoUploadOptimization();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    it('converts a video picked in a chooser opened after the page loaded', async function () {
        startVideoUploadOptimization();
        const chooserModal = buildVideoChooserModal();
        const fileInput = chooserModal.querySelector('input[type="file"]');
        const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');

        container.appendChild(chooserModal);
        await flushPendingWork();
        selectFile(fileInput, pickedFile);
        await flushPendingWork();

        expect(getConversionFor(pickedFile)).toBeDefined();
    });

    describe('without the encoder on the page', function () {
        // Every other spec in this bundle imports the optimizer module, whose
        // own evaluation sets this global, so the bundle-loading path is only
        // reachable once it is taken away.
        let savedVideoOptimizer;

        beforeEach(function () {
            savedVideoOptimizer = window.springfieldVideoOptimizer;
            delete window.springfieldVideoOptimizer;
        });

        afterEach(function () {
            window.springfieldVideoOptimizer = savedVideoOptimizer;
        });

        it('injects the encoder bundle only when an upload form is present', function () {
            attachVideoOptimizerToUploadForms(container);
            expect(
                document.querySelector(`script[src="${EMPTY_BUNDLE_URL}"]`)
            ).toBeNull();

            addVideoUploadFormToPage();
            attachVideoOptimizerToUploadForms(container);

            expect(
                document.querySelector(`script[src="${EMPTY_BUNDLE_URL}"]`)
            ).not.toBeNull();
        });

        it('converts nothing until the injected encoder bundle has loaded', async function () {
            window.VIDEO_OPTIMIZER_BUNDLE_URL = OPTIMIZER_INSTALLING_BUNDLE_URL;
            window.videoOptimizerStandIn = buildVideoOptimizerStandIn();
            const uploadForm = addVideoUploadFormToPage();
            const fileInput = uploadForm.querySelector('input[type="file"]');
            const pickedFile = buildPickedVideoFile('pandas.mp4', 'video/mp4');
            attachVideoOptimizerToUploadForms(container);

            selectFile(fileInput, pickedFile);
            await waitFor(() => getConversionFor(pickedFile));

            expect(getConversionFor(pickedFile)).toBeDefined();
            expect(getStatusMessage(uploadForm)).not.toEqual(
                ENCODER_LOAD_FAILURE_MESSAGE
            );
        });

        it('tells the editor to reload when the encoder bundle will not load', async function () {
            window.VIDEO_OPTIMIZER_BUNDLE_URL = MISSING_BUNDLE_URL;
            const uploadForm = addVideoUploadFormToPage();
            const fileInput = uploadForm.querySelector('input[type="file"]');
            const submitButton = uploadForm.querySelector('button');
            attachVideoOptimizerToUploadForms(container);

            selectFile(
                fileInput,
                buildPickedVideoFile('pandas.mp4', 'video/mp4')
            );
            await waitFor(() => submitButton.disabled === false);

            expect(getStatusMessage(uploadForm)).toEqual(
                ENCODER_LOAD_FAILURE_MESSAGE
            );
            expect(submitButton.disabled).toBe(false);
            expect(fileInput.files.length).toEqual(0);
        });

        it('tells the editor to reload when no encoder bundle is configured', async function () {
            delete window.VIDEO_OPTIMIZER_BUNDLE_URL;
            const uploadForm = addVideoUploadFormToPage();
            const fileInput = uploadForm.querySelector('input[type="file"]');
            attachVideoOptimizerToUploadForms(container);

            selectFile(
                fileInput,
                buildPickedVideoFile('pandas.mp4', 'video/mp4')
            );
            await flushPendingWork();

            expect(getStatusMessage(uploadForm)).toEqual(
                ENCODER_LOAD_FAILURE_MESSAGE
            );
        });
    });
});
