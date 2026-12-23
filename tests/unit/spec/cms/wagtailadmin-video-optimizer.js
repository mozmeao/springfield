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
    Conversion,
    Input,
    Mp4OutputFormat,
    Output,
    Quality,
    WebMOutputFormat,
    canEncodeVideo
} from 'mediabunny';
import {
    BROWSER_VIDEO_ENCODER,
    MAX_FRAME_RATE,
    MAX_SOURCE_BYTES,
    MAX_SOURCE_SECONDS,
    OUTPUT_AUDIO_BITRATE_BITS_PER_SECOND,
    PASS_THROUGH_BUDGET_BYTES,
    RETRY_AUDIO_BITRATE_BITS_PER_SECOND,
    VideoOptimizerError,
    WEB_READY_BUDGET_BYTES,
    convertVideo,
    getAudioConversionOptions,
    getOutputDimensions,
    getOutputFrameRate,
    getOutputName,
    isAlreadyWebReady,
    optimizeVideo,
    readSourceMetadata
} from '../../../../media/js/cms/wagtailadmin-video-optimizer';

// Both engines encode these frames in under two seconds on a developer
// machine; the headroom covers a slower CI runner.
const ENCODE_TIMEOUT_MS = 180000;

const SOURCE_CLIP_WIDTH = 160;
const SOURCE_CLIP_HEIGHT = 120;
const SOURCE_CLIP_FRAME_COUNT = 5;
const SOURCE_CLIP_FRAME_RATE = 5;
const PORTRAIT_CLIP_WIDTH = SOURCE_CLIP_HEIGHT;
const PORTRAIT_CLIP_HEIGHT = SOURCE_CLIP_WIDTH;
const SOURCE_CLIP_AUDIO_SAMPLE_RATE = 48000;

function buildToneAudioBuffer() {
    const tone = new AudioBuffer({
        length: SOURCE_CLIP_AUDIO_SAMPLE_RATE,
        numberOfChannels: 1,
        sampleRate: SOURCE_CLIP_AUDIO_SAMPLE_RATE
    });
    const samples = tone.getChannelData(0);
    for (let sampleNumber = 0; sampleNumber < samples.length; sampleNumber++) {
        samples[sampleNumber] = Math.sin(sampleNumber / 20) * 0.2;
    }
    return tone;
}

/**
 * Encodes a synthetic clip standing in for a video an editor uploads.
 *
 * The clip is VP9 in WebM, the only pairing here that carries an alpha
 * channel, so `alpha: 'keep'` produces a source whose track reports itself
 * transparency-capable. A `backgroundFillStyle` of `'transparent'` leaves the
 * cleared canvas showing through, which is what makes pixels actually
 * transparent. Pass `outputFormat` to wrap the same VP9 video in another
 * container, or `clipWidth` and `clipHeight` to shoot it portrait.
 */
async function encodeSourceClip({
    frameRate = SOURCE_CLIP_FRAME_RATE,
    frameCount = SOURCE_CLIP_FRAME_COUNT,
    alpha = 'discard',
    backgroundFillStyle = '#000000',
    barFillStyle = '#ffffff',
    hasAudioTrack = false,
    outputFormat = new WebMOutputFormat(),
    clipWidth = SOURCE_CLIP_WIDTH,
    clipHeight = SOURCE_CLIP_HEIGHT
} = {}) {
    const canvas = document.createElement('canvas');
    canvas.width = clipWidth;
    canvas.height = clipHeight;
    const drawingContext = canvas.getContext('2d');

    const clipOutput = new Output({
        format: outputFormat,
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
        drawingContext.clearRect(0, 0, clipWidth, clipHeight);
        drawingContext.fillStyle = backgroundFillStyle;
        drawingContext.fillRect(0, 0, clipWidth, clipHeight);
        // The bar moves between frames so the encoder has motion to compress.
        drawingContext.fillStyle = barFillStyle;
        drawingContext.fillRect(
            (frameNumber * 20) % clipWidth,
            0,
            20,
            clipHeight
        );
        await canvasSource.add(frameNumber / frameRate, 1 / frameRate);
    }

    if (audioSource) {
        await audioSource.add(buildToneAudioBuffer());
        audioSource.close();
    }

    await clipOutput.finalize();
    return new Blob([clipOutput.target.buffer], {
        type: outputFormat.mimeType
    });
}

/**
 * Encodes a clip holding a tone and no video track, standing in for an audio
 * file an editor picks by mistake.
 */
async function encodeAudioOnlyClip() {
    const clipOutput = new Output({
        format: new WebMOutputFormat(),
        target: new BufferTarget()
    });
    const audioSource = new AudioBufferSource({
        codec: 'opus',
        bitrate: 64000
    });
    clipOutput.addAudioTrack(audioSource);

    await clipOutput.start();
    await audioSource.add(buildToneAudioBuffer());
    audioSource.close();
    await clipOutput.finalize();

    return new Blob([clipOutput.target.buffer], { type: 'audio/webm' });
}

const buildSourceFile = (clip, name) =>
    new File([clip], name, { type: clip.type });

// Bytes no demuxer can read, sized as the test names. Shadowing size beats
// allocating a real 200 MB buffer, which is slow and memory-hungry on CI.
const buildUnreadableSourceFile = (sizeInBytes) => {
    const sourceFile = new File([new Uint8Array(64)], 'sample_animation.mov', {
        type: 'video/quicktime'
    });
    Object.defineProperty(sourceFile, 'size', { value: sizeInBytes });
    return sourceFile;
};

/**
 * Stands in for the browser's VP9 encoder, returning outputs of the sizes the
 * test names rather than encoding anything.
 *
 * Every real encode of a 160x120 clip lands far under the web-ready budget, so
 * the budget, retry and failure paths are reachable only through a substitute.
 * Each call records the options it was given in conversionOptions, and reports
 * the dimensions a real encode of that source would have produced.
 */
function buildStubVideoEncoder({
    outputSizesInBytes = [],
    isEncoderSupported = true
} = {}) {
    const conversionOptions = [];
    return {
        conversionOptions,
        isSupported: async () => isEncoderSupported,
        convertVideo: async (file, options = {}) => {
            conversionOptions.push(options);
            const outputSizeInBytes =
                outputSizesInBytes[conversionOptions.length - 1];
            if (outputSizeInBytes === undefined) {
                // optimizeVideo rewraps anything but a VideoOptimizerError in
                // copy for the editor, which would hide this diagnostic.
                throw new VideoOptimizerError(
                    `The stub encoder was asked for encode ${conversionOptions.length}, but only ${outputSizesInBytes.length} output sizes were named.`
                );
            }
            const sourceMetadata = await readSourceMetadata(file);
            const { width, height } = getOutputDimensions(
                sourceMetadata.width,
                sourceMetadata.height,
                options.maxLongEdge
            );
            return {
                blob: new Blob([new Uint8Array(outputSizeInBytes)], {
                    type: 'video/webm'
                }),
                name: getOutputName(file.name, false),
                hasAlpha: false,
                width,
                height
            };
        }
    };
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
        it('accepts a file sitting exactly on the pass-through budget', function () {
            expect(
                isAlreadyWebReady({
                    ...webReadyVideo,
                    size: PASS_THROUGH_BUDGET_BYTES
                })
            ).toBe(true);
        });
        it('accepts a conforming file past the size an encode has to fit', function () {
            expect(
                isAlreadyWebReady({
                    ...webReadyVideo,
                    size: WEB_READY_BUDGET_BYTES + 1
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
        it('rejects a conforming webm past the size the server accepts', function () {
            expect(
                isAlreadyWebReady({
                    ...webReadyVideo,
                    size: PASS_THROUGH_BUDGET_BYTES + 1
                })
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
        it('replaces only the last extension of a dotted name', function () {
            expect(getOutputName('sample.v2.mov', false)).toBe(
                'sample.v2.webm'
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
            'reads every field isAlreadyWebReady asks for, plus the alpha capability, the container and the duration',
            async function () {
                const sourceFile = new File(
                    [await encodeSourceClip()],
                    'sample_animation.webm',
                    { type: 'video/webm' }
                );

                const metadata = await readSourceMetadata(sourceFile);

                expect(metadata.codec).toBe('vp9');
                expect(metadata.width).toBe(SOURCE_CLIP_WIDTH);
                expect(metadata.height).toBe(SOURCE_CLIP_HEIGHT);
                expect(metadata.frameRate).toBeCloseTo(
                    SOURCE_CLIP_FRAME_RATE,
                    1
                );
                expect(metadata.size).toBe(sourceFile.size);
                expect(metadata.durationInSeconds).toBeCloseTo(
                    SOURCE_CLIP_FRAME_COUNT / SOURCE_CLIP_FRAME_RATE,
                    1
                );
                expect(metadata.canBeTransparent).toBe(false);
                expect(metadata.isWebMContainer).toBe(true);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'reports the same vp9 video in an mp4 as a non-WebM container',
            async function () {
                const sourceFile = buildSourceFile(
                    await encodeSourceClip({
                        outputFormat: new Mp4OutputFormat()
                    }),
                    'sample_animation.mp4'
                );

                const metadata = await readSourceMetadata(sourceFile);

                expect(metadata.codec).toBe('vp9');
                expect(metadata.isWebMContainer).toBe(false);
            },
            ENCODE_TIMEOUT_MS
        );
    });

    describe('getAudioConversionOptions', function () {
        it('encodes opus at the bitrate it is handed', async function () {
            expect(
                await getAudioConversionOptions(
                    OUTPUT_AUDIO_BITRATE_BITS_PER_SECOND,
                    () => Promise.resolve(true)
                )
            ).toEqual({
                codec: 'opus',
                quality: new Quality({
                    bitrate: OUTPUT_AUDIO_BITRATE_BITS_PER_SECOND
                })
            });
        });

        it('discards audio when the browser cannot encode opus', async function () {
            expect(
                await getAudioConversionOptions(
                    OUTPUT_AUDIO_BITRATE_BITS_PER_SECOND,
                    () => Promise.resolve(false)
                )
            ).toEqual({ discard: true });
        });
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
                expect(result.width).toBe(SOURCE_CLIP_WIDTH);
                expect(result.height).toBe(SOURCE_CLIP_HEIGHT);

                const videoTrack = await getClipVideoTrack(result.blob);
                const packetStats = await videoTrack.computePacketStats();

                expect(await videoTrack.getCodec()).toBe('vp9');
                expect(await videoTrack.getDisplayWidth()).toBe(
                    SOURCE_CLIP_WIDTH
                );
                expect(await videoTrack.getDisplayHeight()).toBe(
                    SOURCE_CLIP_HEIGHT
                );
                expect(packetStats.packetCount).toBe(SOURCE_CLIP_FRAME_COUNT);
                // Zero bits per second would mean the packets are empty:
                // counted by the container, but carrying no encoded pixels.
                expect(packetStats.averageBitrate).toBeGreaterThan(0);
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
            'keeps the audio track of a source that carries one',
            async function () {
                const sourceFile = buildSourceFile(
                    clipWithSound,
                    'sample_animation.mov'
                );
                expect(await getClipAudioTrack(sourceFile)).not.toBeNull();

                const result = await convertVideo(sourceFile);

                expect(await getClipAudioTrack(result.blob)).not.toBeNull();
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'adds no audio track to a silent source',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov')
                );

                expect(await getClipAudioTrack(result.blob)).toBeNull();
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'caps the output at the long edge it is given',
            async function () {
                const result = await convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov'),
                    { maxLongEdge: SOURCE_CLIP_WIDTH / 2 }
                );

                expect(result.width).toBe(SOURCE_CLIP_WIDTH / 2);
                expect(result.height).toBe(SOURCE_CLIP_HEIGHT / 2);

                const videoTrack = await getClipVideoTrack(result.blob);

                expect(await videoTrack.getDisplayWidth()).toBe(
                    SOURCE_CLIP_WIDTH / 2
                );
                expect(await videoTrack.getDisplayHeight()).toBe(
                    SOURCE_CLIP_HEIGHT / 2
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

        it(
            'cancels the conversion when its signal aborts part-way',
            async function () {
                const cancellations = spyOn(
                    Conversion.prototype,
                    'cancel'
                ).and.callThrough();
                const stopRequest = new AbortController();

                // execute() reports progress once before it encodes a
                // single frame, so aborting from the first report always
                // lands with the encode still to run.
                const encode = convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov'),
                    {
                        signal: stopRequest.signal,
                        onProgress: () => stopRequest.abort()
                    }
                );

                await expectAsync(encode).toBeRejected();
                expect(cancellations).toHaveBeenCalled();
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'stops listening to the signal once the encode has finished',
            async function () {
                const cancellations = spyOn(
                    Conversion.prototype,
                    'cancel'
                ).and.callThrough();
                const stopRequest = new AbortController();

                await convertVideo(
                    buildSourceFile(opaqueClip, 'sample_animation.mov'),
                    { signal: stopRequest.signal }
                );
                stopRequest.abort();

                expect(cancellations).not.toHaveBeenCalled();
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'cancels an encode whose signal aborted before it was asked for',
            async function () {
                const cancellations = spyOn(
                    Conversion.prototype,
                    'cancel'
                ).and.callThrough();
                const stopRequest = new AbortController();
                stopRequest.abort();

                await expectAsync(
                    convertVideo(
                        buildSourceFile(opaqueClip, 'sample_animation.mov'),
                        { signal: stopRequest.signal }
                    )
                ).toBeRejected();
                expect(cancellations).toHaveBeenCalled();
            },
            ENCODE_TIMEOUT_MS
        );
    });

    describe('optimizeVideo', function () {
        let webReadyClip;
        let transparentWebReadyClip;
        let thirtyFramesPerSecondClip;
        let webReadyMp4Clip;
        let portraitClip;
        let audioOnlyClip;
        let overLongMp4Clip;
        let overLongWebMClip;
        let atDurationCapMp4Clip;

        beforeAll(async function () {
            webReadyClip = await encodeSourceClip();
            transparentWebReadyClip = await encodeSourceClip({
                alpha: 'keep',
                backgroundFillStyle: 'transparent',
                barFillStyle: 'rgba(255, 0, 0, 0.5)'
            });
            thirtyFramesPerSecondClip = await encodeSourceClip({
                frameRate: 30,
                frameCount: 30
            });
            webReadyMp4Clip = await encodeSourceClip({
                outputFormat: new Mp4OutputFormat()
            });
            portraitClip = await encodeSourceClip({
                clipWidth: PORTRAIT_CLIP_WIDTH,
                clipHeight: PORTRAIT_CLIP_HEIGHT,
                frameRate: 30,
                frameCount: 30
            });
            audioOnlyClip = await encodeAudioOnlyClip();
            // At one frame a second, a clip a second past the duration cap
            // costs only 61 frames to encode.
            overLongMp4Clip = await encodeSourceClip({
                frameRate: 1,
                frameCount: MAX_SOURCE_SECONDS + 1,
                outputFormat: new Mp4OutputFormat()
            });
            overLongWebMClip = await encodeSourceClip({
                frameRate: 1,
                frameCount: MAX_SOURCE_SECONDS + 1
            });
            atDurationCapMp4Clip = await encodeSourceClip({
                frameRate: 1,
                frameCount: MAX_SOURCE_SECONDS,
                outputFormat: new Mp4OutputFormat()
            });
        }, ENCODE_TIMEOUT_MS);

        const buildVideoToConvert = () =>
            buildSourceFile(thirtyFramesPerSecondClip, 'sample_animation.mov');

        it(
            'submits a conforming webm untouched rather than inflating it',
            async function () {
                const encoder = buildStubVideoEncoder();
                const sourceFile = buildSourceFile(
                    webReadyClip,
                    'hand-cut.webm'
                );

                const result = await optimizeVideo(sourceFile, { encoder });

                expect(result.blob).toBe(sourceFile);
                expect(result.name).toBe('hand-cut.webm');
                expect(Object.keys(result).sort()).toEqual(['blob', 'name']);
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'submits a conforming webm over the encode budget untouched',
            async function () {
                const encoder = buildStubVideoEncoder();
                // Every clip encoded here is a few hundred bytes, far short
                // of the gap between the two budgets. Padding past the WebM
                // Segment leaves the container parseable, so the file still
                // reads as the hand-cut video it stands in for.
                const sourceFile = new File(
                    [webReadyClip, new Uint8Array(WEB_READY_BUDGET_BYTES)],
                    'hand-cut-large.webm',
                    { type: 'video/webm' }
                );
                expect(sourceFile.size).toBeGreaterThan(WEB_READY_BUDGET_BYTES);
                expect(sourceFile.size).toBeLessThan(PASS_THROUGH_BUDGET_BYTES);

                const result = await optimizeVideo(sourceFile, { encoder });

                expect(result.blob).toBe(sourceFile);
                expect(result.name).toBe('hand-cut-large.webm');
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'gives a conforming webm the .webm name the server will accept',
            async function () {
                const encoder = buildStubVideoEncoder();
                const sourceFile = buildSourceFile(
                    webReadyClip,
                    'hand-cut.mp4'
                );

                const result = await optimizeVideo(sourceFile, { encoder });

                // The bytes are WebM, so this file is submitted as it is; the
                // model's FileExtensionValidator reads the name alone.
                expect(result.blob).toBe(sourceFile);
                expect(result.name).toBe('hand-cut.webm');
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'swaps only the extension of a conforming webm named with dots',
            async function () {
                const encoder = buildStubVideoEncoder();

                const result = await optimizeVideo(
                    buildSourceFile(webReadyClip, 'logo.v2.mp4'),
                    { encoder }
                );

                expect(result.name).toBe('logo.v2.webm');
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'marks a conforming transparent webm it passes through with -alpha',
            async function () {
                const encoder = buildStubVideoEncoder();
                const sourceFile = buildSourceFile(
                    transparentWebReadyClip,
                    'logo.webm'
                );

                const result = await optimizeVideo(sourceFile, { encoder });

                // Without the marker Safari gets a video it cannot play.
                // flare-animations.es6.js matches -alpha in the stored name to
                // swap in a poster image instead.
                expect(result.name).toBe('logo-alpha.webm');
                expect(result.blob).toBe(sourceFile);
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'strips -alpha from a conforming opaque webm it passes through',
            async function () {
                const encoder = buildStubVideoEncoder();

                const webmResult = await optimizeVideo(
                    buildSourceFile(webReadyClip, 'logo-alpha.webm'),
                    { encoder }
                );
                const mislabelledResult = await optimizeVideo(
                    buildSourceFile(webReadyClip, 'logo-alpha.mp4'),
                    { encoder }
                );

                // With the marker Safari shows a poster image where the video
                // should play.
                expect(webmResult.name).toBe('logo.webm');
                expect(mislabelledResult.name).toBe('logo.webm');
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'drops a trailing -alpha an opaque source was named with',
            async function () {
                const encoder = buildStubVideoEncoder();

                const result = await optimizeVideo(
                    buildSourceFile(webReadyClip, 'widget-alpha.webm'),
                    { encoder }
                );

                // A name ending in -alpha means transparency and nothing
                // else, so the release channel an editor meant here is cut.
                // flare-animations.es6.js has only the name to read, and
                // keeping the word would hand Safari a poster for an opaque
                // video.
                expect(result.name).toBe('widget.webm');
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'strips the stored suffix when a downloaded file is uploaded again',
            async function () {
                const encoder = buildStubVideoEncoder();

                const storedResult = await optimizeVideo(
                    buildSourceFile(
                        transparentWebReadyClip,
                        'logo-alpha_a1b2c3d.webm'
                    ),
                    { encoder }
                );
                const twiceStoredResult = await optimizeVideo(
                    buildSourceFile(
                        transparentWebReadyClip,
                        'logo-alpha_a1b2c3d_e4f5g6h.webm'
                    ),
                    { encoder }
                );

                // Storage adds a random suffix to every upload, so a file
                // downloaded and sent back up arrives carrying one. The name
                // has to settle rather than grow a suffix each round trip.
                expect(storedResult.name).toBe('logo-alpha.webm');
                expect(twiceStoredResult.name).toBe('logo-alpha.webm');
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'encodes a conforming vp9 video that is not in a webm container',
            async function () {
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [400]
                });

                const result = await optimizeVideo(
                    buildSourceFile(webReadyMp4Clip, 'hand-cut.mp4'),
                    { encoder }
                );

                // The server stores WebM alone, so an mp4 that meets every
                // encoding limit still has to be rewrapped.
                expect(encoder.conversionOptions.length).toBe(1);
                expect(result.name).toBe('hand-cut.webm');
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'submits the first encode when it comes in on the budget',
            async function () {
                const notices = [];
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [WEB_READY_BUDGET_BYTES]
                });

                const result = await optimizeVideo(buildVideoToConvert(), {
                    encoder,
                    onNotice: (notice) => notices.push(notice)
                });

                expect(encoder.conversionOptions.length).toBe(1);
                expect(notices).toEqual([]);
                expect(result.blob.size).toBe(WEB_READY_BUDGET_BYTES);
                expect(result.name).toBe('sample_animation.webm');
                expect(Object.keys(result).sort()).toEqual(['blob', 'name']);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'retries at reduced resolution when the first encode is over budget',
            async function () {
                const reportProgress = (progress) => progress;
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [
                        WEB_READY_BUDGET_BYTES + 1,
                        WEB_READY_BUDGET_BYTES
                    ]
                });

                const result = await optimizeVideo(buildVideoToConvert(), {
                    encoder,
                    onProgress: reportProgress
                });

                expect(encoder.conversionOptions.length).toBe(2);
                expect(
                    encoder.conversionOptions[0].maxLongEdge
                ).toBeUndefined();
                expect(encoder.conversionOptions[1].maxLongEdge).toBe(
                    SOURCE_CLIP_WIDTH / 2
                );
                expect(
                    encoder.conversionOptions[0].audioBitrate
                ).toBeUndefined();
                expect(encoder.conversionOptions[1].audioBitrate).toBe(
                    RETRY_AUDIO_BITRATE_BITS_PER_SECOND
                );
                expect(encoder.conversionOptions[0].onProgress).toBe(
                    reportProgress
                );
                expect(encoder.conversionOptions[1].onProgress).toBe(
                    reportProgress
                );
                expect(result.blob.size).toBe(WEB_READY_BUDGET_BYTES);
                expect(Object.keys(result).sort()).toEqual(['blob', 'name']);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'refuses an oversized source as stopped rather than as too large',
            async function () {
                const stopRequest = new AbortController();
                const encoder = buildStubVideoEncoder();
                stopRequest.abort();

                // Nothing reads the signal before optimizeVideo, so a stop
                // clicked while the encoder bundle downloads arrives here
                // already aborted. The size refusal would be an answer about
                // a file the editor is no longer waiting on.
                await expectAsync(
                    optimizeVideo(
                        buildUnreadableSourceFile(MAX_SOURCE_BYTES + 1),
                        {
                            encoder,
                            signal: stopRequest.signal
                        }
                    )
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /this conversion was stopped/i
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'refuses a conforming webm stopped while its metadata was read',
            async function () {
                const stopRequest = new AbortController();
                const encoder = buildStubVideoEncoder();
                const sourceFile = buildSourceFile(
                    webReadyClip,
                    'hand-cut.webm'
                );

                // Demuxing the source is the slow step the editor is most
                // likely to stop during, and it has begun by the time this
                // aborts: optimizeVideo has run as far as its first await.
                const conversion = optimizeVideo(sourceFile, {
                    encoder,
                    signal: stopRequest.signal
                });
                stopRequest.abort();

                await expectAsync(conversion).toBeRejectedWithError(
                    VideoOptimizerError,
                    /this conversion was stopped/i
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'hands the stop signal to the retry as well as the first encode',
            async function () {
                const stopRequest = new AbortController();
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [WEB_READY_BUDGET_BYTES + 1, 400]
                });

                await optimizeVideo(buildVideoToConvert(), {
                    encoder,
                    signal: stopRequest.signal
                });

                expect(encoder.conversionOptions[0].signal).toBe(
                    stopRequest.signal
                );
                expect(encoder.conversionOptions[1].signal).toBe(
                    stopRequest.signal
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'retries a portrait source on the height that is its long edge',
            async function () {
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [WEB_READY_BUDGET_BYTES + 1, 400]
                });

                await optimizeVideo(
                    buildSourceFile(portraitClip, 'tall_animation.mov'),
                    { encoder }
                );

                expect(encoder.conversionOptions[1].maxLongEdge).toBe(
                    PORTRAIT_CLIP_HEIGHT / 2
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'tells the editor what changed when it retried, never silently',
            async function () {
                const notices = [];
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [WEB_READY_BUDGET_BYTES + 1, 400]
                });

                await optimizeVideo(buildVideoToConvert(), {
                    encoder,
                    onNotice: (notice) => notices.push(notice)
                });

                expect(notices.length).toBe(1);
                expect(notices[0]).toContain('1.0 MB');
                expect(notices[0]).toContain('80x60');
                expect(notices[0]).toContain('sound');
                expect(notices[0]).toContain('uploaded');
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'throws with the manual path named when the retry is still over budget',
            async function () {
                const notices = [];
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [
                        4 * WEB_READY_BUDGET_BYTES,
                        2 * WEB_READY_BUDGET_BYTES
                    ]
                });

                await expectAsync(
                    optimizeVideo(buildVideoToConvert(), {
                        encoder,
                        onNotice: (notice) => notices.push(notice)
                    })
                ).toBeRejectedWithError(VideoOptimizerError, /ask whoever/i);

                expect(encoder.conversionOptions.length).toBe(2);
                // A notice here would tell the editor a smaller version is on
                // its way up, immediately before the message saying nothing is.
                expect(notices).toEqual([]);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'ends the manual path message with the step the editor takes',
            async function () {
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [
                        4 * WEB_READY_BUDGET_BYTES,
                        2 * WEB_READY_BUDGET_BYTES
                    ]
                });

                await expectAsync(
                    optimizeVideo(buildVideoToConvert(), { encoder })
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /ask whoever prepares your videos for a web-ready \.webm, then upload that instead\.$/
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'names the size the second encode came out at, printed above the budget',
            async function () {
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [
                        2 * WEB_READY_BUDGET_BYTES,
                        WEB_READY_BUDGET_BYTES + 1
                    ]
                });

                // The retry's single byte over the budget rounds up to 1.1 MB,
                // so the message cannot read "this video is 1.0 MB, over the
                // 1.0 MB a converted video has to fit".
                await expectAsync(
                    optimizeVideo(buildVideoToConvert(), { encoder })
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /is 1\.1 MB, over the 1\.0 MB/
                );
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'throws before submitting when the engine cannot encode vp9',
            async function () {
                const encoder = buildStubVideoEncoder({
                    isEncoderSupported: false
                });

                await expectAsync(
                    optimizeVideo(buildVideoToConvert(), { encoder })
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /cannot convert video/
                );

                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'never submits the original file when encoding is impossible',
            async function () {
                const encoder = buildStubVideoEncoder({
                    isEncoderSupported: false
                });
                let optimizerResult = null;
                let optimizerError = null;

                try {
                    optimizerResult = await optimizeVideo(
                        buildVideoToConvert(),
                        { encoder }
                    );
                } catch (caughtError) {
                    optimizerError = caughtError;
                }

                // Returning a blob is how a file reaches the upload form, so
                // the source must not come back as the result.
                expect(optimizerResult).toBeNull();
                expect(optimizerError).toBeInstanceOf(VideoOptimizerError);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'submits a conforming webm even when the engine cannot encode vp9',
            async function () {
                const encoder = buildStubVideoEncoder({
                    isEncoderSupported: false
                });
                const sourceFile = buildSourceFile(
                    webReadyClip,
                    'hand-cut.webm'
                );

                const result = await optimizeVideo(sourceFile, { encoder });

                expect(result.blob).toBe(sourceFile);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'turns an encoder that fails mid-run into a message for the editor',
            async function () {
                const encoderFailure = new TypeError('the encoder stopped');
                const encoder = {
                    isSupported: async () => true,
                    convertVideo: async () => {
                        throw encoderFailure;
                    }
                };
                let optimizerError = null;

                try {
                    await optimizeVideo(buildVideoToConvert(), { encoder });
                } catch (caughtError) {
                    optimizerError = caughtError;
                }

                expect(optimizerError).toBeInstanceOf(VideoOptimizerError);
                expect(optimizerError.message).toContain(
                    'could not be converted'
                );
                // The console keeps what went wrong; the message the editor
                // reads names none of it.
                expect(optimizerError.cause).toBe(encoderFailure);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'tells the editor a file with no video track was not uploaded',
            async function () {
                const encoder = buildStubVideoEncoder();

                await expectAsync(
                    optimizeVideo(
                        buildSourceFile(audioOnlyClip, 'voiceover.webm'),
                        { encoder }
                    )
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /no video.*nothing was uploaded/i
                );

                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'refuses a source past the size cap before reading anything out of it',
            async function () {
                const encoder = buildStubVideoEncoder();
                // Reaching readSourceMetadata at all would reject with a
                // different message.
                const sourceFile = buildUnreadableSourceFile(
                    MAX_SOURCE_BYTES + 1
                );

                await expectAsync(
                    optimizeVideo(sourceFile, { encoder })
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /This file is 200\.1 MB, over the 200\.0 MB.*ask whoever/
                );

                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'refuses a source past the duration cap when it is an mp4 that has to be encoded',
            async function () {
                const encoder = buildStubVideoEncoder();

                await expectAsync(
                    optimizeVideo(
                        buildSourceFile(overLongMp4Clip, 'long_animation.mp4'),
                        { encoder }
                    )
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /This video is 61 seconds, over the 60 seconds.*ask whoever/
                );

                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'submits the same over-long video untouched when it arrives as a conforming webm',
            async function () {
                const encoder = buildStubVideoEncoder();
                const sourceFile = buildSourceFile(
                    overLongWebMClip,
                    'long_animation.webm'
                );

                const result = await optimizeVideo(sourceFile, { encoder });

                // The duration cap bounds how long an encode runs, and this
                // file is never encoded.
                expect(result.blob).toBe(sourceFile);
                expect(result.name).toBe('long_animation.webm');
                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'encodes an mp4 sitting exactly on the duration cap',
            async function () {
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [1000]
                });

                const result = await optimizeVideo(
                    buildSourceFile(atDurationCapMp4Clip, 'at_cap.mp4'),
                    { encoder }
                );

                expect(result.name).toBe('at_cap.webm');
                expect(encoder.conversionOptions.length).toBe(1);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'encodes an over-long source whose container records no duration',
            async function () {
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [1000]
                });
                // A fragmented mp4 records no duration for
                // getDurationFromMetadata to read.
                const sourceFile = buildSourceFile(
                    await encodeSourceClip({
                        frameRate: 1,
                        frameCount: MAX_SOURCE_SECONDS + 1,
                        outputFormat: new Mp4OutputFormat({
                            fastStart: 'fragmented'
                        })
                    }),
                    'screen_recording.mp4'
                );

                const result = await optimizeVideo(sourceFile, { encoder });

                expect(result.name).toBe('screen_recording.webm');
                expect(encoder.conversionOptions.length).toBe(1);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'reads a source sitting exactly on the size cap rather than refusing it',
            async function () {
                const encoder = buildStubVideoEncoder();
                const sourceFile = buildUnreadableSourceFile(MAX_SOURCE_BYTES);

                // Failing at the demux is how this file shows it got past the
                // size check. A parseable clip cannot stand in: mediabunny
                // would read past the 64 bytes the shadowed size claims.
                await expectAsync(
                    optimizeVideo(sourceFile, { encoder })
                ).toBeRejectedWithError(
                    VideoOptimizerError,
                    /could not be converted/
                );

                expect(encoder.conversionOptions.length).toBe(0);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'keeps a successful encode when the editor callback throws',
            async function () {
                const noticeFailure = new TypeError('the notice element went');
                const encoder = buildStubVideoEncoder({
                    outputSizesInBytes: [WEB_READY_BUDGET_BYTES + 1, 400]
                });

                // The encode is already done by the time the notice goes out,
                // so a broken callback must not be reported as a conversion
                // that failed.
                await expectAsync(
                    optimizeVideo(buildVideoToConvert(), {
                        encoder,
                        onNotice: () => {
                            throw noticeFailure;
                        }
                    })
                ).toBeRejectedWith(noticeFailure);
            },
            ENCODE_TIMEOUT_MS
        );

        it(
            'encodes with the browser when no encoder is supplied',
            async function () {
                const result = await optimizeVideo(
                    buildSourceFile(webReadyMp4Clip, 'hand-cut.mp4')
                );

                expect(result.name).toBe('hand-cut.webm');
                expect(result.blob.size).toBeGreaterThan(0);

                const videoTrack = await getClipVideoTrack(result.blob);

                expect(await videoTrack.getCodec()).toBe('vp9');
            },
            ENCODE_TIMEOUT_MS
        );

        it('asks mediabunny about vp9 and encodes through convertVideo', async function () {
            expect(await BROWSER_VIDEO_ENCODER.isSupported()).toBe(
                await canEncodeVideo('vp9')
            );
            expect(BROWSER_VIDEO_ENCODER.convertVideo).toBe(convertVideo);
        });

        it('exposes its API on window for the init script', function () {
            expect(window.springfieldVideoOptimizer.optimizeVideo).toBe(
                optimizeVideo
            );
            expect(window.springfieldVideoOptimizer.VideoOptimizerError).toBe(
                VideoOptimizerError
            );
        });
    });
});
