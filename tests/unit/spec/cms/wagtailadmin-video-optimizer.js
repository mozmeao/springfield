/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import {
    ALL_FORMATS,
    AudioBufferSource,
    BlobSource,
    BufferTarget,
    CanvasSource,
    Input,
    Output,
    Quality,
    WebMOutputFormat
} from 'mediabunny';
import {
    MAX_FRAME_RATE,
    PROBE_FRAME_COUNT,
    PROBE_FRAME_RATE,
    PROBE_HEIGHT,
    PROBE_WIDTH,
    WEB_READY_BUDGET_BYTES,
    convertVideo,
    encodeProbeClip,
    getOutputDimensions,
    getOutputFrameRate,
    getOutputName,
    isAlreadyWebReady,
    readSourceMetadata
} from '../../../../media/js/cms/wagtailadmin-video-optimizer';

// Both engines encode these frames in under two seconds on a developer
// machine; the headroom covers a slower CI runner.
const ENCODE_TIMEOUT_MS = 180000;

const SOURCE_CLIP_AUDIO_SAMPLE_RATE = 48000;

/**
 * Encodes a synthetic clip standing in for a video an editor uploads.
 *
 * The clip is VP9 in WebM, the only pairing here that carries an alpha
 * channel, so `alpha: 'keep'` produces a source whose track reports itself
 * transparency-capable. A `backgroundFillStyle` of `'transparent'` leaves the
 * cleared canvas showing through, which is what makes pixels actually
 * transparent.
 */
async function encodeSourceClip({
    frameRate = PROBE_FRAME_RATE,
    frameCount = PROBE_FRAME_COUNT,
    alpha = 'discard',
    backgroundFillStyle = '#000000',
    barFillStyle = '#ffffff',
    hasAudioTrack = false
} = {}) {
    const canvas = document.createElement('canvas');
    canvas.width = PROBE_WIDTH;
    canvas.height = PROBE_HEIGHT;
    const drawingContext = canvas.getContext('2d');

    const clipOutput = new Output({
        format: new WebMOutputFormat(),
        target: new BufferTarget()
    });
    const canvasSource = new CanvasSource(canvas, {
        codec: 'vp9',
        alpha,
        quality: new Quality({ quantizer: 40, bitrate: 200000 })
    });
    clipOutput.addVideoTrack(canvasSource, { frameRate });

    const audioSource = hasAudioTrack
        ? new AudioBufferSource({ codec: 'opus', bitrate: 64000 })
        : null;
    if (audioSource) {
        clipOutput.addAudioTrack(audioSource);
    }

    await clipOutput.start();

    for (let frameNumber = 0; frameNumber < frameCount; frameNumber++) {
        drawingContext.clearRect(0, 0, PROBE_WIDTH, PROBE_HEIGHT);
        drawingContext.fillStyle = backgroundFillStyle;
        drawingContext.fillRect(0, 0, PROBE_WIDTH, PROBE_HEIGHT);
        // The bar moves between frames so the encoder has motion to compress.
        drawingContext.fillStyle = barFillStyle;
        drawingContext.fillRect(
            (frameNumber * 20) % PROBE_WIDTH,
            0,
            20,
            PROBE_HEIGHT
        );
        await canvasSource.add(frameNumber / frameRate, 1 / frameRate);
    }

    if (audioSource) {
        const tone = new AudioBuffer({
            length: SOURCE_CLIP_AUDIO_SAMPLE_RATE,
            numberOfChannels: 1,
            sampleRate: SOURCE_CLIP_AUDIO_SAMPLE_RATE
        });
        const samples = tone.getChannelData(0);
        for (
            let sampleNumber = 0;
            sampleNumber < samples.length;
            sampleNumber++
        ) {
            samples[sampleNumber] = Math.sin(sampleNumber / 20) * 0.2;
        }
        await audioSource.add(tone);
        audioSource.close();
    }

    await clipOutput.finalize();
    return new Blob([clipOutput.target.buffer], { type: 'video/webm' });
}

const getClipVideoTrack = (clip) =>
    new Input({
        source: new BlobSource(clip),
        formats: ALL_FORMATS
    }).getPrimaryVideoTrack();

const getClipAudioTrack = (clip) =>
    new Input({
        source: new BlobSource(clip),
        formats: ALL_FORMATS
    }).getPrimaryAudioTrack();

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

    describe('readSourceMetadata', function () {
        it(
            'reads every field isAlreadyWebReady asks for, plus the alpha capability',
            async function () {
                const sourceFile = new File(
                    [await encodeSourceClip()],
                    'sample_animation.webm',
                    { type: 'video/webm' }
                );

                const metadata = await readSourceMetadata(sourceFile);

                expect(metadata.codec).toBe('vp9');
                expect(metadata.width).toBe(PROBE_WIDTH);
                expect(metadata.height).toBe(PROBE_HEIGHT);
                expect(metadata.frameRate).toBeCloseTo(PROBE_FRAME_RATE, 1);
                expect(metadata.size).toBe(sourceFile.size);
                expect(metadata.canBeTransparent).toBe(false);
            },
            ENCODE_TIMEOUT_MS
        );
    });

    describe('convertVideo', function () {
        let opaqueClip;
        let transparentClip;
        let opaqueAlphaCapableClip;
        let thirtyFramesPerSecondClip;
        let clipWithSound;

        beforeAll(async function () {
            opaqueClip = await encodeSourceClip();
            transparentClip = await encodeSourceClip({
                alpha: 'keep',
                backgroundFillStyle: 'transparent',
                barFillStyle: 'rgba(255, 0, 0, 0.5)'
            });
            opaqueAlphaCapableClip = await encodeSourceClip({
                alpha: 'keep',
                backgroundFillStyle: 'rgba(0, 0, 0, 1)',
                barFillStyle: 'rgba(255, 0, 0, 1)'
            });
            thirtyFramesPerSecondClip = await encodeSourceClip({
                frameRate: 30,
                frameCount: 30
            });
            clipWithSound = await encodeSourceClip({ hasAudioTrack: true });
        }, ENCODE_TIMEOUT_MS);

        const buildSourceFile = (clip, name) =>
            new File([clip], name, { type: 'video/webm' });

        it(
            'converts a source file to a playable webm named after it',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov')
                );

                expect(result.name).toBe('sample_animation.webm');
                expect(result.blob instanceof Blob).toBe(true);
                expect(result.blob.type).toBe('video/webm');
                expect(result.blob.size).toBeGreaterThan(0);
                expect(result.width).toBe(PROBE_WIDTH);
                expect(result.height).toBe(PROBE_HEIGHT);

                const videoTrack = await getClipVideoTrack(result.blob);
                const packetStats = await videoTrack.computePacketStats();

                expect(await videoTrack.getCodec()).toBe('vp9');
                expect(await videoTrack.getDisplayWidth()).toBe(PROBE_WIDTH);
                expect(await videoTrack.getDisplayHeight()).toBe(PROBE_HEIGHT);
                expect(packetStats.packetCount).toBe(PROBE_FRAME_COUNT);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'strips -alpha from the name of a source with no alpha channel',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(opaqueClip, 'widget-dark-1-alpha.mov')
                );

                expect(result.hasAlpha).toBe(false);
                expect(result.name).toBe('widget-dark-1.webm');
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'keeps the alpha channel of a transparent source and marks its name',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(transparentClip, 'widget-1.mov')
                );

                expect(result.hasAlpha).toBe(true);
                expect(result.name).toBe('widget-1-alpha.webm');

                const videoTrack = await getClipVideoTrack(result.blob);

                expect(await videoTrack.canBeTransparent()).toBe(true);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'keeps -alpha on an alpha-capable source whose every pixel is opaque',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(
                        opaqueAlphaCapableClip,
                        'widget-2-alpha.mov'
                    )
                );

                // The source track reports that it may carry transparency, not
                // that it does, so this output keeps an alpha channel nothing
                // uses and the Safari poster that the name asks for.
                expect(result.hasAlpha).toBe(true);
                expect(result.name).toBe('widget-2-alpha.webm');
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'resamples a source shot above the preset down to it',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(
                        thirtyFramesPerSecondClip,
                        'sample_animation.mov'
                    )
                );

                const videoTrack = await getClipVideoTrack(result.blob);
                const frameRateMetrics =
                    await videoTrack.computeFrameRateMetrics();

                expect(frameRateMetrics.bestGuessFrameRate).toBeCloseTo(
                    MAX_FRAME_RATE,
                    1
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'drops the audio track of a source that carries one',
            async function () {
                const sourceFile = buildSourceFile(
                    clipWithSound,
                    'sample_animation.mov'
                );
                expect(await getClipAudioTrack(sourceFile)).not.toBeNull();

                const result = await convertVideo(sourceFile);

                expect(await getClipAudioTrack(result.blob)).toBeNull();
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'caps the output at the long edge it is given',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov'),
                    { maxLongEdge: PROBE_WIDTH / 2 }
                );

                expect(result.width).toBe(PROBE_WIDTH / 2);
                expect(result.height).toBe(PROBE_HEIGHT / 2);

                const videoTrack = await getClipVideoTrack(result.blob);

                expect(await videoTrack.getDisplayWidth()).toBe(
                    PROBE_WIDTH / 2
                );
                expect(await videoTrack.getDisplayHeight()).toBe(
                    PROBE_HEIGHT / 2
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'reports encoding progress as a fraction of the whole file',
            async function () {
                const reportedProgress = [];

                await convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov'),
                    {
                        onProgress: (progress) =>
                            reportedProgress.push(progress)
                    }
                );

                expect(reportedProgress.length).toBeGreaterThan(0);
                reportedProgress.forEach((progress) => {
                    expect(progress).toBeGreaterThanOrEqual(0);
                    expect(progress).toBeLessThanOrEqual(1);
                });
            },
            ENCODE_TIMEOUT_MS
        );
    });
});
