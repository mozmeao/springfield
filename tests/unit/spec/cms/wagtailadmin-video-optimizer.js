/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import { ALL_FORMATS, BlobSource, Input } from 'mediabunny';
import {
    PROBE_FRAME_COUNT,
    PROBE_HEIGHT,
    PROBE_WIDTH,
    WEB_READY_BUDGET_BYTES,
    encodeProbeClip,
    getOutputDimensions,
    getOutputFrameRate,
    getOutputName,
    isAlreadyWebReady
} from '../../../../media/js/cms/wagtailadmin-video-optimizer';

// Both engines encode these frames in under two seconds on a developer
// machine; the headroom covers a slower CI runner.
const ENCODE_TIMEOUT_MS = 180000;

describe('wagtailadmin-video-optimizer.js', function () {
    describe('encodeProbeClip', function () {
        it(
            'encodes a webm clip that re-opens with every frame it was given',
            async function () {
                const clip = await encodeProbeClip();

                const clipInput = new Input({
                    source: new BlobSource(clip),
                    formats: ALL_FORMATS
                });
                const videoTrack = await clipInput.getPrimaryVideoTrack();
                const packetStats = await videoTrack.computePacketStats();

                expect(videoTrack.displayWidth).toBe(PROBE_WIDTH);
                expect(videoTrack.displayHeight).toBe(PROBE_HEIGHT);
                expect(packetStats.packetCount).toBe(PROBE_FRAME_COUNT);
                // Zero bits per second would mean the packets are empty:
                // counted by the container, but carrying no encoded pixels.
                expect(packetStats.averageBitrate).toBeGreaterThan(0);
            },
            ENCODE_TIMEOUT_MS
        );
    });

    describe('isAlreadyWebReady', function () {
        const webReadyVideo = {
            codec: 'vp9',
            frameRate: 15,
            width: 1600,
            height: 842,
            size: 138452
        };

        it('accepts a vp9 file already inside every preset limit', function () {
            expect(isAlreadyWebReady(webReadyVideo)).toBe(true);
        });
        it('accepts a file sitting exactly on the web-ready budget', function () {
            expect(
                isAlreadyWebReady({
                    ...webReadyVideo,
                    size: WEB_READY_BUDGET_BYTES
                })
            ).toBe(true);
        });
        it('rejects a 4K 30fps webm that is under the upload limit but not web-ready', function () {
            expect(
                isAlreadyWebReady({
                    ...webReadyVideo,
                    frameRate: 30,
                    width: 3840,
                    height: 2160
                })
            ).toBe(false);
        });
        it('rejects a portrait source whose height alone is over the cap', function () {
            expect(
                isAlreadyWebReady({
                    ...webReadyVideo,
                    width: 1080,
                    height: 3840
                })
            ).toBe(false);
        });
        it('rejects a conforming webm that is over the web-ready budget', function () {
            expect(
                isAlreadyWebReady({ ...webReadyVideo, size: 2 * 1024 * 1024 })
            ).toBe(false);
        });
        it('rejects a non-VP9 codec', function () {
            expect(isAlreadyWebReady({ ...webReadyVideo, codec: 'vp8' })).toBe(
                false
            );
        });
    });

    describe('getOutputDimensions', function () {
        it('caps the long edge without changing the aspect ratio', function () {
            expect(getOutputDimensions(3840, 2160, 1920)).toEqual({
                width: 1920,
                height: 1080
            });
        });
        it('never upscales a source smaller than the cap', function () {
            expect(getOutputDimensions(900, 600, 1920)).toEqual({
                width: 900,
                height: 600
            });
        });
        it('rounds odd dimensions up to even, which VP9 4:2:0 requires', function () {
            expect(getOutputDimensions(417, 299, 1920)).toEqual({
                width: 418,
                height: 300
            });
        });
        it('caps the long edge when the source is portrait', function () {
            expect(getOutputDimensions(1080, 3840, 1920)).toEqual({
                width: 540,
                height: 1920
            });
        });
        it('does not exceed the cap when the scale factor rounds up in floating point', function () {
            expect(getOutputDimensions(2094, 1178, 1920)).toEqual({
                width: 1920,
                height: 1082
            });
        });
    });

    describe('getOutputFrameRate', function () {
        it('resamples a 60fps source down to the preset', function () {
            expect(getOutputFrameRate(60, 15)).toBe(15);
        });
        it('leaves a 12fps source alone rather than inventing frames', function () {
            expect(getOutputFrameRate(12, 15)).toBe(12);
        });
    });

    describe('getOutputName', function () {
        it('names an opaque conversion of an mp4', function () {
            expect(getOutputName('sample_animation.mp4', false)).toBe(
                'sample_animation.webm'
            );
        });
        it('leaves -alpha alone in the middle of a name', function () {
            expect(getOutputName('my-alpha-clip.mov', false)).toBe(
                'my-alpha-clip.webm'
            );
        });
        it('adds -alpha when a mov encodes with transparency', function () {
            expect(getOutputName('ODIN-logo.mov', true)).toBe(
                'ODIN-logo-alpha.webm'
            );
        });
        it('keeps -alpha exactly once when the source already carries it', function () {
            expect(getOutputName('widget-dark-1-alpha.webm', true)).toBe(
                'widget-dark-1-alpha.webm'
            );
        });
        it('strips -alpha when the output came out opaque', function () {
            expect(getOutputName('widget-dark-1-alpha.webm', false)).toBe(
                'widget-dark-1.webm'
            );
        });
        it('strips -alpha from a stored file re-uploaded with its random suffix', function () {
            expect(
                getOutputName('widget-dark-1-alpha_a1b2c3d.webm', false)
            ).toBe('widget-dark-1.webm');
        });
        it('strips -alpha from a copy carrying two stacked suffixes', function () {
            expect(
                getOutputName('widget-dark-1-alpha_a1b2c3d_e4f5g6h.webm', false)
            ).toBe('widget-dark-1.webm');
        });
        it('keeps -alpha once when a suffixed transparent file is re-encoded', function () {
            expect(
                getOutputName('widget-dark-1-alpha_a1b2c3d.webm', true)
            ).toBe('widget-dark-1-alpha.webm');
        });
    });
});
