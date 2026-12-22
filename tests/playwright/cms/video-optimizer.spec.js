/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

'use strict';

const path = require('path');
const { test, expect } = require('@playwright/test');

// media/js/cms/wagtailadmin-video-optimizer-init.js attaches to this input and
// writes its progress and failures into this panel.
const VIDEO_UPLOAD_INPUT_SELECTOR = 'input[type="file"][accept*=".webm"]';
const STATUS_PANEL_SELECTOR = '[data-video-optimizer-status]';
const CRITICAL_STATUS_PANEL_SELECTOR = `${STATUS_PANEL_SELECTOR}.help-critical`;

const FIXTURE_CLIP_PATH = path.join(__dirname, 'fixtures', 'tiny-clip.mp4');
const FIXTURE_CLIP_WIDTH = 160;
const FIXTURE_CLIP_HEIGHT = 120;

// The encode runs in software in the test container, where Firefox takes tens
// of seconds over even a ten-frame clip.
const CONVERSION_TIMEOUT_MS = 3 * 60 * 1000;

// Posting the converted clip is a kilobyte over the loopback, so a wait this
// long means the server answered with something other than the stored file.
const UPLOAD_TIMEOUT_MS = 30 * 1000;

// The two refusals media/js/cms/wagtailadmin-video-optimizer.js tells apart:
// an engine with no VP9 encoder, and a file the encoder choked on. Neither
// message is translated.
const UNSUPPORTED_ENGINE_MESSAGE = /cannot convert video/;
const FAILED_CONVERSION_MESSAGE = /could not be converted/;

const MEDIA_LIBRARY_URL = '/cms-admin/media/';
const MEDIA_VIDEO_ADD_URL = '/cms-admin/media/video/add/';
const MEDIA_VIDEO_CHOOSER_URL = '/cms-admin/media/chooser/video/';
const MEDIA_VIDEO_CHOOSER_UPLOAD_URL = '/cms-admin/media/video/chooser/upload/';

/**
 * Reports whether this engine can decode the fixture and encode VP9, which is
 * what a conversion needs of it.
 *
 * An engine missing either is expected to refuse the upload rather than send
 * the file the editor picked.
 */
async function getVideoConversionSupport(page) {
    return page.evaluate(
        async ([width, height]) => {
            const isConfigSupported = async (codecApi, config) => {
                if (typeof codecApi === 'undefined') {
                    return false;
                }
                try {
                    const support = await codecApi.isConfigSupported(config);
                    return support.supported === true;
                } catch {
                    return false;
                }
            };
            return {
                // The fixture is H.264 Constrained Baseline level 1.0, which a
                // decoder reporting this level 3.0 configuration also covers.
                canDecodeFixture: await isConfigSupported(window.VideoDecoder, {
                    codec: 'avc1.42001e',
                    codedWidth: width,
                    codedHeight: height
                }),
                canEncodeWebM: await isConfigSupported(window.VideoEncoder, {
                    codec: 'vp09.00.10.08',
                    width,
                    height
                })
            };
        },
        [FIXTURE_CLIP_WIDTH, FIXTURE_CLIP_HEIGHT]
    );
}

/**
 * Reads the engine's conversion support and records it on the test, so a run
 * reports which branch each engine took.
 */
async function recordVideoConversionSupport(page, testInfo) {
    const conversionSupport = await getVideoConversionSupport(page);
    testInfo.annotations.push({
        type: 'video-conversion-support',
        description: JSON.stringify(conversionSupport)
    });
    return conversionSupport;
}

function canConvertVideo(conversionSupport) {
    return (
        conversionSupport.canDecodeFixture && conversionSupport.canEncodeWebM
    );
}

function getRefusalMessage(conversionSupport) {
    return conversionSupport.canEncodeWebM
        ? FAILED_CONVERSION_MESSAGE
        : UNSUPPORTED_ENGINE_MESSAGE;
}

// The library is looked up by title, so no two uploads may share one, here or
// in an earlier run against the same database.
function getUploadTitle(testInfo) {
    return `playwright ${testInfo.testId} ${Date.now()}`;
}

function getSelectedFileNames(fileInput) {
    return fileInput.evaluate((input) =>
        Array.from(input.files).map((file) => file.name)
    );
}

/**
 * Adds the chooser's upload form to the page the way the chooser modal does,
 * as a subtree fetched after the page has loaded.
 *
 * The fragment's Stimulus controllers are stripped before it is added: the tab
 * controller hides every panel until a tab is clicked, and nothing clicks one
 * outside the modal.
 */
async function addChooserUploadFormToPage(page) {
    await page.evaluate(async (chooserUrl) => {
        const chooserResponse = await fetch(chooserUrl);
        const { html } = await chooserResponse.json();
        const modalBody = document.createElement('div');
        modalBody.innerHTML = html;
        modalBody
            .querySelectorAll('[data-controller]')
            .forEach((element) => element.removeAttribute('data-controller'));
        modalBody
            .querySelectorAll('[role="tabpanel"]')
            .forEach((panel) => panel.removeAttribute('hidden'));
        document.body.appendChild(modalBody);
    }, MEDIA_VIDEO_CHOOSER_URL);
}

/**
 * Posts the chooser's upload form and waits for the upload to come back.
 *
 * The form is submitted through the DOM because the panel it was added to
 * sits under the admin sidebar, which takes the click meant for its button.
 */
async function submitChooserUploadForm(page, uploadForm) {
    await uploadForm.evaluate((form) => form.requestSubmit());
    await page.waitForURL(MEDIA_VIDEO_CHOOSER_UPLOAD_URL);
}

/**
 * Takes the encoder away from the page, which is what an engine without
 * WebCodecs video encoding looks like to the conversion.
 */
async function removeVideoEncoderFromPage(page) {
    await page.addInitScript(() => {
        delete window.VideoEncoder;
    });
}

/**
 * Waits for the conversion to put a WebM in place of the file that was picked.
 */
async function expectConvertedSelection(fileInput) {
    await expect
        .poll(() => getSelectedFileNames(fileInput), {
            timeout: CONVERSION_TIMEOUT_MS
        })
        .toEqual([expect.stringMatching(/\.webm$/)]);
}

/**
 * Waits for the conversion to give the editor refusalMessage and drop the
 * selection, which is what keeps the unconverted file from being posted.
 *
 * The message is matched because it is what tells one refusal from another:
 * an engine that cannot encode is told to try Firefox or Chrome, where a file
 * the encoder choked on is told to convert it by hand.
 */
async function expectRefusedSelection(fileInput, uploadForm, refusalMessage) {
    await expect(
        uploadForm.locator(`${CRITICAL_STATUS_PANEL_SELECTOR} p`)
    ).toHaveText(refusalMessage, { timeout: CONVERSION_TIMEOUT_MS });
    await expect.poll(() => getSelectedFileNames(fileInput)).toEqual([]);
}

/**
 * Opens the media library filtered to the entry stored under title, and
 * returns its row.
 *
 * Searching rather than reading the first page keeps the other tests' uploads,
 * and every earlier run's, out of the way.
 */
async function getLibraryRow(page, title) {
    await page.goto(`${MEDIA_LIBRARY_URL}?q=${encodeURIComponent(title)}`);
    return page.locator('tr', {
        has: page.getByRole('link', { name: title, exact: true })
    });
}

async function expectStoredWebM(page, title) {
    const libraryRow = await getLibraryRow(page, title);
    await expect(libraryRow.locator('a[href$=".webm"]')).toHaveCount(1);
}

async function expectNothingStored(page, title) {
    const libraryRow = await getLibraryRow(page, title);
    await expect(libraryRow).toHaveCount(0);
}

/**
 * Waits for an upload posted from the media add form to be stored.
 *
 * A file the server rejects re-renders the form, which is reported here with
 * the server's own message rather than as a wait that never ends.
 */
async function expectUploadStored(page, uploadForm) {
    const uploadErrors = uploadForm.locator('.error-message');
    await expect
        .poll(
            async () => {
                if (new URL(page.url()).pathname === MEDIA_LIBRARY_URL) {
                    return 'stored';
                }
                const reportedErrors = await uploadErrors.allTextContents();
                return reportedErrors.length > 0
                    ? reportedErrors.join(' ').trim()
                    : 'uploading';
            },
            { timeout: UPLOAD_TIMEOUT_MS }
        )
        .toBe('stored');
}

test.describe('CMS video upload conversion', () => {
    test('the media add form stores a WebM converted from the picked file', async ({
        page
    }, testInfo) => {
        test.setTimeout(CONVERSION_TIMEOUT_MS);

        await page.goto(MEDIA_VIDEO_ADD_URL);
        const conversionSupport = await recordVideoConversionSupport(
            page,
            testInfo
        );
        const uploadForm = page.locator('form[enctype="multipart/form-data"]');
        const fileInput = uploadForm.locator(VIDEO_UPLOAD_INPUT_SELECTOR);
        const uploadTitle = getUploadTitle(testInfo);

        await fileInput.setInputFiles(FIXTURE_CLIP_PATH);
        await uploadForm.locator('#id_title').fill(uploadTitle);

        if (canConvertVideo(conversionSupport)) {
            await expectConvertedSelection(fileInput);
            await uploadForm.locator('button[type="submit"]').click();
            await expectUploadStored(page, uploadForm);
            await expectStoredWebM(page, uploadTitle);
        } else {
            await expectRefusedSelection(
                fileInput,
                uploadForm,
                getRefusalMessage(conversionSupport)
            );
            await uploadForm.locator('button[type="submit"]').click();
            await expect(page).toHaveURL(MEDIA_VIDEO_ADD_URL);
            await expectNothingStored(page, uploadTitle);
        }
    });

    test('the chooser modal stores a WebM converted from the picked file', async ({
        page
    }, testInfo) => {
        test.setTimeout(CONVERSION_TIMEOUT_MS);

        await page.goto(MEDIA_LIBRARY_URL);
        const conversionSupport = await recordVideoConversionSupport(
            page,
            testInfo
        );
        await addChooserUploadFormToPage(page);

        const uploadForm = page.locator('form.media-upload');
        const fileInput = uploadForm.locator(VIDEO_UPLOAD_INPUT_SELECTOR);
        const uploadTitle = getUploadTitle(testInfo);

        await fileInput.setInputFiles(FIXTURE_CLIP_PATH);
        await uploadForm
            .locator('#id_media-chooser-upload-title')
            .fill(uploadTitle);

        if (canConvertVideo(conversionSupport)) {
            await expectConvertedSelection(fileInput);
            await submitChooserUploadForm(page, uploadForm);
            await expectStoredWebM(page, uploadTitle);
        } else {
            await expectRefusedSelection(
                fileInput,
                uploadForm,
                getRefusalMessage(conversionSupport)
            );
            await submitChooserUploadForm(page, uploadForm);
            await expectNothingStored(page, uploadTitle);
        }
    });

    test('an engine without a video encoder keeps the picked file off the server', async ({
        page
    }, testInfo) => {
        test.setTimeout(CONVERSION_TIMEOUT_MS);

        await removeVideoEncoderFromPage(page);
        await page.goto(MEDIA_VIDEO_ADD_URL);
        const conversionSupport = await recordVideoConversionSupport(
            page,
            testInfo
        );
        expect(conversionSupport.canEncodeWebM).toBe(false);

        const uploadForm = page.locator('form[enctype="multipart/form-data"]');
        const fileInput = uploadForm.locator(VIDEO_UPLOAD_INPUT_SELECTOR);
        const uploadTitle = getUploadTitle(testInfo);

        await fileInput.setInputFiles(FIXTURE_CLIP_PATH);
        await uploadForm.locator('#id_title').fill(uploadTitle);

        await expectRefusedSelection(
            fileInput,
            uploadForm,
            UNSUPPORTED_ENGINE_MESSAGE
        );
        await uploadForm.locator('button[type="submit"]').click();
        await expect(page).toHaveURL(MEDIA_VIDEO_ADD_URL);
        await expectNothingStored(page, uploadTitle);
    });
});
