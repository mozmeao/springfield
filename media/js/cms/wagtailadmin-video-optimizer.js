/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/* Browser-side WebM encoding, built on WebCodecs with mediabunny doing the
 * muxing and demuxing.
 */

import {
    ALL_FORMATS,
    BlobSource,
    BufferTarget,
    CanvasSource,
    Conversion,
    Input,
    Output,
    Quality,
    WebMOutputFormat,
    canEncodeVideo
} from 'mediabunny';

const VIDEO_CODEC = 'vp9';

// Re-encoding is skipped below this size. The upload validator accepts up to
// 5 MB, which is far more than a page should load.
export const WEB_READY_BUDGET_BYTES = 1024 * 1024;
export const MAX_FRAME_RATE = 15;
export const MAX_LONG_EDGE = 1920;

export const PROBE_WIDTH = 160;
export const PROBE_HEIGHT = 120;
export const PROBE_FRAME_COUNT = 5;
const PROBE_FRAME_RATE = 5;
const PROBE_QUANTIZER = 40;
const PROBE_BITRATE_BITS_PER_SECOND = 200000;

/**
 * Reports whether an uploaded video already meets every encoding preset limit
 * and is small enough that re-encoding it would buy nothing.
 */
export function isAlreadyWebReady({ codec, frameRate, width, height, size }) {
    return (
        codec === VIDEO_CODEC &&
        frameRate <= MAX_FRAME_RATE &&
        Math.max(width, height) <= MAX_LONG_EDGE &&
        size <= WEB_READY_BUDGET_BYTES
    );
}

// VP9 4:2:0 chroma subsampling requires even dimensions.
function roundUpToEvenPixels(length) {
    return Math.ceil(length / 2) * 2;
}

/**
 * Returns the encoded dimensions for a source of the given size, capping the
 * long edge at maxLongEdge and keeping the aspect ratio.
 *
 * A source already within the cap keeps its dimensions.
 */
export function getOutputDimensions(
    width,
    height,
    maxLongEdge = MAX_LONG_EDGE
) {
    const scale = Math.min(1, maxLongEdge / Math.max(width, height));
    // Clamping before the rounding keeps the cap exact. A long edge of 2094
    // scaled by 1920 / 2094 comes back as 1920.0000000000002, which rounds up
    // to 1922 and then fails isAlreadyWebReady.
    const getScaledLength = (length) =>
        roundUpToEvenPixels(Math.min(length * scale, maxLongEdge));
    return {
        width: getScaledLength(width),
        height: getScaledLength(height)
    };
}

/**
 * Returns the encoded frame rate for a source shot at sourceFrameRate.
 *
 * A source slower than the cap keeps its own rate rather than having frames
 * interpolated into it.
 */
export function getOutputFrameRate(
    sourceFrameRate,
    maxFrameRate = MAX_FRAME_RATE
) {
    return Math.min(sourceFrameRate, maxFrameRate);
}

// media/js/cms/components/flare-animations.es6.js matches `-alpha` in a
// stored filename to swap the video for its poster image on Safari.
// A stored file carries a random 7-character suffix, as `name-alpha_a1b2c3d`,
// and re-uploading a downloaded copy stacks another one on the end.
const TRAILING_ALPHA_MARKER = /-alpha(?:_[A-Za-z0-9]{7})*$/i;

/**
 * Returns the `.webm` filename to save an encode of originalName under, with
 * the `-alpha` marker present exactly when the encode kept transparency.
 *
 * An opaque file that keeps the marker shows a still picture on Safari where
 * it should play.
 */
export function getOutputName(originalName, outputHasAlpha) {
    const withoutExtension = originalName.replace(/\.[^.]*$/, '');
    const baseName = withoutExtension.replace(TRAILING_ALPHA_MARKER, '');
    return `${baseName}${outputHasAlpha ? '-alpha' : ''}.webm`;
}

/**
 * Encodes a few synthetic frames to a WebM blob, then re-encodes that blob.
 *
 * Throws an error if the browser has no VP9 encoder, or if either encode fails.
 */
export async function encodeProbeClip() {
    if (!(await canEncodeVideo(VIDEO_CODEC))) {
        throw new Error('This browser cannot encode VP9 video.');
    }

    const quality = new Quality({
        quantizer: PROBE_QUANTIZER,
        bitrate: PROBE_BITRATE_BITS_PER_SECOND
    });

    const canvas = document.createElement('canvas');
    canvas.width = PROBE_WIDTH;
    canvas.height = PROBE_HEIGHT;
    const drawingContext = canvas.getContext('2d');

    const muxedOutput = new Output({
        format: new WebMOutputFormat(),
        target: new BufferTarget()
    });
    const canvasSource = new CanvasSource(canvas, {
        codec: VIDEO_CODEC,
        quality
    });
    muxedOutput.addVideoTrack(canvasSource, { frameRate: PROBE_FRAME_RATE });
    await muxedOutput.start();

    for (let frameNumber = 0; frameNumber < PROBE_FRAME_COUNT; frameNumber++) {
        drawingContext.fillStyle = '#000000';
        drawingContext.fillRect(0, 0, PROBE_WIDTH, PROBE_HEIGHT);
        // The bar moves between frames so the encoder has motion to compress.
        drawingContext.fillStyle = '#ffffff';
        drawingContext.fillRect(frameNumber * 20, 0, 20, PROBE_HEIGHT);
        await canvasSource.add(
            frameNumber / PROBE_FRAME_RATE,
            1 / PROBE_FRAME_RATE
        );
    }

    await muxedOutput.finalize();
    const muxedClip = new Blob([muxedOutput.target.buffer], {
        type: 'video/webm'
    });

    // Re-opening the muxed clip runs the demux-and-convert path, which reaches
    // the encoder through Conversion rather than through CanvasSource. The
    // frameRate and quality options below are what make this an encode: drop
    // them and Conversion copies the encoded packets across untouched.
    const convertedOutput = new Output({
        format: new WebMOutputFormat(),
        target: new BufferTarget()
    });
    const conversion = await Conversion.init({
        input: new Input({
            source: new BlobSource(muxedClip),
            formats: ALL_FORMATS
        }),
        output: convertedOutput,
        video: {
            codec: VIDEO_CODEC,
            frameRate: PROBE_FRAME_RATE,
            quality
        }
    });
    await conversion.execute();

    return new Blob([convertedOutput.target.buffer], { type: 'video/webm' });
}

// Webpack tree-shakes an entry's exports away when no bundled module imports
// them, which would leave the encoder out of the built file entirely.
window.springfieldVideoOptimizerProbe = encodeProbeClip;
