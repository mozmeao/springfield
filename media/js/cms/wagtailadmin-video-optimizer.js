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

// VP9 4:2:0 chroma subsampling requires even dimensions.
export const PROBE_WIDTH = 160;
export const PROBE_HEIGHT = 120;

export const PROBE_FRAME_COUNT = 5;
const PROBE_FRAME_RATE = 5;
const PROBE_QUANTIZER = 40;
const PROBE_BITRATE_BITS_PER_SECOND = 200000;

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
