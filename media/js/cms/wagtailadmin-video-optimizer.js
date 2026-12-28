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
    Conversion,
    Input,
    Output,
    Quality,
    WebMInputFormat,
    WebMOutputFormat,
    canEncodeAudio,
    canEncodeVideo
} from 'mediabunny';

const VIDEO_CODEC = 'vp9';
const AUDIO_CODEC = 'opus';

/**
 * A conversion that stopped, carrying a message written for the editor who
 * picked the file.
 */
export class VideoOptimizerError extends Error {
    name = 'VideoOptimizerError';
}

// The size an encode has to come in at or under. A second encode still over
// it is refused rather than uploaded.
export const WEB_READY_BUDGET_BYTES = 1024 * 1024;

// The size a conforming file may reach and still go up as it arrived. It
// mirrors WEBM_MAX_UPLOAD_SIZE_BYTES in springfield/settings/base.py: past
// that the upload form refuses the file whatever this module hands it.
export const PASS_THROUGH_BUDGET_BYTES = 5 * 1024 * 1024;

// A source over this is refused rather than converted in the tab. Demuxing and
// re-encoding one runs for minutes, with BufferTarget holding the whole output
// in memory the entire time.
export const MAX_SOURCE_BYTES = 200 * 1024 * 1024;

// How long an encode may run, not how long a video may be: a longer video
// still goes up when it arrives already conforming and under
// PASS_THROUGH_BUDGET_BYTES. Firefox took around four minutes a pass over 15
// seconds of 1080p, and getOutputDimensions caps the long edge at
// MAX_LONG_EDGE, so a minute of source costs at worst around half an hour
// over the two passes getWebReadyVideo may run.
export const MAX_SOURCE_SECONDS = 60;

export const MAX_FRAME_RATE = 15;
export const MAX_LONG_EDGE = 1920;

// The lowest quantizer whose output fits WEB_READY_BUDGET_BYTES. Chrome 158
// scales VP9 quantizers over 0-255 and encodes a 1400x674 60 fps 1,564 KB
// screen capture to 1,669,700 bytes at 160, 1,062,974 at 188 and 982,184
// at 189.
const OUTPUT_QUANTIZER = 189;

// Chromium before 145 caps the VP9 quantizer at 63, which puts
// OUTPUT_QUANTIZER out of range and hands the encode to this bitrate instead,
// at 997,950 bytes for the same capture. Firefox honours neither: it returns
// 1,922,992 bytes for that capture whatever both are set to.
const OUTPUT_BITRATE_BITS_PER_SECOND = 500000;

// A minute of sound at this rate takes around 470 KB of
// WEB_READY_BUDGET_BYTES.
export const OUTPUT_AUDIO_BITRATE_BITS_PER_SECOND = 64000;

// A clip long enough to exhaust the budget on sound alone cannot be rescued by
// a resolution cut, so the retry halves the audio rate too.
export const RETRY_AUDIO_BITRATE_BITS_PER_SECOND = 32000;

/**
 * Reports whether an uploaded video already meets every encoding preset limit
 * and is within PASS_THROUGH_BUDGET_BYTES, so it can be stored as it arrived.
 *
 * A file this far prepared is judged against the pass-through budget and not
 * against the tighter WEB_READY_BUDGET_BYTES, because re-encoding it here
 * comes out larger rather than smaller.
 */
export function isAlreadyWebReady({ codec, frameRate, width, height, size }) {
    return (
        codec === VIDEO_CODEC &&
        frameRate <= MAX_FRAME_RATE &&
        Math.max(width, height) <= MAX_LONG_EDGE &&
        size <= PASS_THROUGH_BUDGET_BYTES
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
 * Returns the filename to save a video uploaded as originalName under, with
 * the `-alpha` marker present exactly when the stored video carries an alpha
 * channel.
 *
 * An opaque file that keeps the marker shows a still picture on Safari where
 * it should play.
 *
 * The extension is always `.webm`: a file is stored under the extension it
 * arrives with, and wagtailmedia's FileExtensionValidator rejects everything
 * else.
 */
export function getOutputName(originalName, outputHasAlpha) {
    const withoutExtension = originalName.replace(/\.[^.]*$/, '');
    const baseName = withoutExtension.replace(TRAILING_ALPHA_MARKER, '');
    return `${baseName}${outputHasAlpha ? '-alpha' : ''}.webm`;
}

const BYTES_IN_A_MEGABYTE = 1024 * 1024;

// Rounding up keeps a file a byte over the budget from printing as the budget,
// which would read as "this video is 1.0 MB, over the 1.0 MB a converted video
// has to fit". A tenth of a megabyte is the only step, so a size can be
// overstated by up to around 100 KB.
const getMegabyteLabel = (sizeInBytes) => {
    const tenthsOfAMegabyte = Math.ceil(
        (sizeInBytes * 10) / BYTES_IN_A_MEGABYTE
    );
    return `${(tenthsOfAMegabyte / 10).toFixed(1)} MB`;
};

const MANUAL_CONVERSION_INSTRUCTION =
    'Either convert this video to a .webm file, or ask whoever prepares your ' +
    'videos for a web-ready .webm, then upload that instead.';

const UNSUPPORTED_ENGINE_MESSAGE =
    'This browser cannot convert video, so nothing was uploaded. Try again in ' +
    'Firefox or Chrome.';

const UNEXPECTED_FAILURE_MESSAGE =
    'This video could not be converted to a .webm file, so nothing was uploaded. ' +
    MANUAL_CONVERSION_INSTRUCTION;

const CONVERSION_STOPPED_MESSAGE =
    'This conversion was stopped, so nothing was uploaded.';

const getOversizedSourceMessage = (sizeInBytes) =>
    `This file is ${getMegabyteLabel(sizeInBytes)}, over the ` +
    `${getMegabyteLabel(MAX_SOURCE_BYTES)} that can be converted in the ` +
    `browser, so nothing was uploaded. ${MANUAL_CONVERSION_INSTRUCTION}`;

// Rounding up for the same reason getMegabyteLabel does: 60.4 seconds printed
// as 60 would read as "60 seconds, over the 60 seconds".
const getOverLongSourceMessage = (durationInSeconds) =>
    `This video is ${Math.ceil(durationInSeconds)} seconds, over the ` +
    `${MAX_SOURCE_SECONDS} seconds that can be converted in the browser, so ` +
    `nothing was uploaded. ${MANUAL_CONVERSION_INSTRUCTION}`;

const NO_VIDEO_TRACK_MESSAGE =
    'This file has no video in it, so nothing was uploaded. Pick a video file ' +
    'and try again.';

const getOverBudgetMessage = ({ blob, width, height }) =>
    `Even at ${width}x${height} this video is ${getMegabyteLabel(blob.size)}, ` +
    `over the ${getMegabyteLabel(WEB_READY_BUDGET_BYTES)} a converted video ` +
    `has to fit, so nothing was uploaded. ${MANUAL_CONVERSION_INSTRUCTION}`;

const getReducedEncodeMessage = ({ width, height }) =>
    `This video came out over ${getMegabyteLabel(WEB_READY_BUDGET_BYTES)}, ` +
    `so it was encoded again at ${width}x${height}, with any sound in it at ` +
    'lower quality. That smaller version is the one that will be uploaded, ' +
    'so check it looks and sounds right before you publish.';

async function getRequiredVideoTrack(sourceInput) {
    const videoTrack = await sourceInput.getPrimaryVideoTrack();
    if (!videoTrack) {
        throw new VideoOptimizerError(NO_VIDEO_TRACK_MESSAGE);
    }
    return videoTrack;
}

async function getTrackMetadata(videoTrack, fileSizeInBytes) {
    // computeFrameRateMetrics derives a frame rate from the timestamps of the
    // first 256 packets, which is the only frame rate a track reports.
    const frameRateMetrics = await videoTrack.computeFrameRateMetrics();
    return {
        codec: await videoTrack.getCodec(),
        frameRate: frameRateMetrics.bestGuessFrameRate,
        width: await videoTrack.getDisplayWidth(),
        height: await videoTrack.getDisplayHeight(),
        size: fileSizeInBytes,
        canBeTransparent: await videoTrack.canBeTransparent()
    };
}

/**
 * Reads everything isAlreadyWebReady judges an uploaded file on, together with
 * how long it runs, whether its video track may carry transparency and
 * whether it arrived in a WebM container.
 *
 * durationInSeconds is null for a file whose container records no duration.
 *
 * Throws a VideoOptimizerError if the file holds no video track.
 */
export async function readSourceMetadata(file) {
    const sourceInput = new Input({
        source: new BlobSource(file),
        formats: ALL_FORMATS
    });
    const sourceTrack = await getRequiredVideoTrack(sourceInput);
    const sourceFormat = await sourceInput.getFormat();
    return {
        ...(await getTrackMetadata(sourceTrack, file.size)),
        // getDurationFromMetadata takes the length the container records.
        // computeDuration would read every packet of every track, which on a
        // source just under MAX_SOURCE_BYTES is the stall being removed.
        durationInSeconds: await sourceInput.getDurationFromMetadata(),
        // Read from the bytes, not the extension: an .mp4 renamed .webm is
        // still an .mp4 file.
        isWebMContainer: sourceFormat instanceof WebMInputFormat
    };
}

/**
 * Returns the audio options for a conversion: an Opus track at the given
 * bitrate, or an instruction to discard the audio.
 *
 * canEncodeAudioCodec stands in for mediabunny's canEncodeAudio, which probes
 * Opus at two channels and 48 kHz rather than the source's own layout.
 */
export async function getAudioConversionOptions(
    bitrate,
    canEncodeAudioCodec = canEncodeAudio
) {
    if (!(await canEncodeAudioCodec(AUDIO_CODEC))) {
        // Asking for Opus anyway ends in mediabunny's own
        // no_encodable_target_codec discard, which logs a console warning that
        // a discard asked for does not. That path retries at a fallback
        // channel count and sample rate, so it can keep a track this probe
        // turned down.
        return { discard: true };
    }
    // A Quality forces mediabunny to transcode, so this rate reaches even a
    // source whose audio is already Opus and could have been copied across.
    return { codec: AUDIO_CODEC, quality: new Quality({ bitrate }) };
}

/**
 * Encodes a video file to a VP9 WebM blob that meets the preset limits, and
 * returns it with the name to store it under.
 *
 * The source's audio track is re-encoded to Opus at audioBitrate, or dropped
 * where the browser cannot encode Opus. maxLongEdge overrides the preset cap.
 * onProgress is called with the completed fraction of the encode. Aborting
 * signal stops the encode, and rejects with mediabunny's own
 * ConversionCanceledError rather than a VideoOptimizerError.
 *
 * Throws a VideoOptimizerError if the file holds no video track.
 */
export async function convertVideo(
    file,
    {
        onProgress,
        maxLongEdge = MAX_LONG_EDGE,
        audioBitrate = OUTPUT_AUDIO_BITRATE_BITS_PER_SECOND,
        signal
    } = {}
) {
    const sourceInput = new Input({
        source: new BlobSource(file),
        formats: ALL_FORMATS
    });
    const sourceTrack = await getRequiredVideoTrack(sourceInput);
    const sourceMetadata = await getTrackMetadata(sourceTrack, file.size);
    const { width, height } = getOutputDimensions(
        sourceMetadata.width,
        sourceMetadata.height,
        maxLongEdge
    );

    // canBeTransparent reports that the track may carry alpha, not that any
    // pixel is transparent, so a wholly opaque source with an alpha channel
    // encodes with one and earns a Safari poster it does not need. Sampling
    // decoded frames instead risks stripping `-alpha` from an animation that
    // is transparent only in the frames the sample missed, which breaks the
    // Safari fallback for a video that depends on it.
    const hasAlpha = sourceMetadata.canBeTransparent;

    const convertedOutput = new Output({
        format: new WebMOutputFormat(),
        target: new BufferTarget()
    });
    const conversion = await Conversion.init({
        input: sourceInput,
        output: convertedOutput,
        video: {
            codec: VIDEO_CODEC,
            width,
            height,
            fit: 'contain',
            frameRate: getOutputFrameRate(sourceMetadata.frameRate),
            alpha: hasAlpha ? 'keep' : 'discard',
            // A quantizer passed alongside codec rather than inside Quality is
            // dropped, which makes every value encode to identical bytes.
            quality: new Quality({
                quantizer: OUTPUT_QUANTIZER,
                bitrate: OUTPUT_BITRATE_BITS_PER_SECOND
            }),
            forceTranscode: true
        },
        audio: await getAudioConversionOptions(audioBitrate)
    });
    if (onProgress) {
        conversion.onProgress = onProgress;
    }

    const cancelConversion = () => conversion.cancel();
    if (signal) {
        // addEventListener never fires for a signal that aborted while
        // Conversion.init was reading the source, so an already-aborted
        // signal cancels here instead. A cancelled conversion makes execute()
        // throw rather than start.
        if (signal.aborted) {
            await conversion.cancel();
        } else {
            signal.addEventListener('abort', cancelConversion);
        }
    }
    try {
        await conversion.execute();
    } finally {
        if (signal) {
            signal.removeEventListener('abort', cancelConversion);
        }
    }

    return {
        blob: new Blob([convertedOutput.target.buffer], {
            type: 'video/webm'
        }),
        name: getOutputName(file.name, hasAlpha),
        hasAlpha,
        width,
        height
    };
}

// optimizeVideo reaches WebCodecs only through this object, so a caller can
// hand it output sizes instead of running an encode.
export const BROWSER_VIDEO_ENCODER = {
    isSupported: () => canEncodeVideo(VIDEO_CODEC),
    convertVideo
};

// Halving the long edge quarters the pixel count, which is as deep as one
// retry can cut.
const RETRY_LONG_EDGE_SCALE = 0.5;

/**
 * Throws a VideoOptimizerError if signal has aborted, so a caller that never
 * reads the signal still gets a message written for the editor.
 */
function throwIfStopped(signal) {
    if (signal && signal.aborted) {
        throw new VideoOptimizerError(CONVERSION_STOPPED_MESSAGE);
    }
}

/**
 * Returns the web-ready blob for an uploaded file, the name to store it under,
 * and the message to show the editor when a second, smaller encode was needed.
 *
 * The blob is the file itself when it already conforms, otherwise an encode
 * that fits WEB_READY_BUDGET_BYTES.
 *
 * Throws a VideoOptimizerError for a source past MAX_SOURCE_BYTES, for one
 * past MAX_SOURCE_SECONDS that has to be encoded, and for a signal that has
 * aborted.
 */
async function getWebReadyVideo(file, { onProgress, encoder, signal }) {
    throwIfStopped(signal);

    // readSourceMetadata demuxes the file, and on a multi-gigabyte source that
    // read is itself part of the stall, so the size is checked ahead of it.
    if (file.size > MAX_SOURCE_BYTES) {
        throw new VideoOptimizerError(getOversizedSourceMessage(file.size));
    }

    const sourceMetadata = await readSourceMetadata(file);
    // Demuxing is the longest step a conforming file goes through, and the
    // pass-through return below runs no encode that would notice the signal
    // itself.
    throwIfStopped(signal);

    // Re-encoding an already-optimised VP9 file inflates it: 135 KB in,
    // 157 KB out. A file cut by hand leaves here, so the support check below
    // must not get the chance to reject it.
    const isSubmittableAsIs =
        sourceMetadata.isWebMContainer && isAlreadyWebReady(sourceMetadata);
    if (isSubmittableAsIs) {
        // The marker comes off the track, not off what the editor typed, so a
        // hand-cut file and an encode of the same video both get the Safari
        // poster or neither does.
        return {
            blob: file,
            name: getOutputName(file.name, sourceMetadata.canBeTransparent)
        };
    }

    // Only an encode costs the time MAX_SOURCE_SECONDS bounds, so this check
    // sits after the pass-through return above. Refusing ahead of it would
    // turn away the long hand-cut WebM that return exists to let through. A
    // null duration is one the container does not record. An unknown length
    // lets the file through rather than refusing it.
    if (
        sourceMetadata.durationInSeconds !== null &&
        sourceMetadata.durationInSeconds > MAX_SOURCE_SECONDS
    ) {
        throw new VideoOptimizerError(
            getOverLongSourceMessage(sourceMetadata.durationInSeconds)
        );
    }

    if (!(await encoder.isSupported())) {
        throw new VideoOptimizerError(UNSUPPORTED_ENGINE_MESSAGE);
    }

    const firstEncode = await encoder.convertVideo(file, {
        onProgress,
        signal
    });
    if (firstEncode.blob.size <= WEB_READY_BUDGET_BYTES) {
        return { blob: firstEncode.blob, name: firstEncode.name };
    }

    // Retry smaller rather than at lower quality: Firefox returns
    // byte-identical output whatever OUTPUT_QUANTIZER and
    // OUTPUT_BITRATE_BITS_PER_SECOND are set to, so a quality retry would
    // report a change it had not made. Chromium before 145 shrinks little
    // either, encoding to OUTPUT_BITRATE_BITS_PER_SECOND at any frame size;
    // those encodes fall through to the throw below.
    const reducedEncode = await encoder.convertVideo(file, {
        onProgress,
        signal,
        maxLongEdge: Math.round(
            Math.max(firstEncode.width, firstEncode.height) *
                RETRY_LONG_EDGE_SCALE
        ),
        audioBitrate: RETRY_AUDIO_BITRATE_BITS_PER_SECOND
    });
    if (reducedEncode.blob.size > WEB_READY_BUDGET_BYTES) {
        throw new VideoOptimizerError(getOverBudgetMessage(reducedEncode));
    }

    return {
        blob: reducedEncode.blob,
        name: reducedEncode.name,
        reducedEncodeNotice: getReducedEncodeMessage(reducedEncode)
    };
}

/**
 * Returns {blob, name}: a web-ready WebM for an uploaded file and the name to
 * store it under.
 *
 * onProgress is called with the completed fraction of each encode, onNotice
 * with a message for the editor when the file had to be encoded a second time
 * at a smaller size and lower audio quality. encoder stands in for the
 * browser's own. Aborting signal stops whichever encode is running.
 *
 * Throws a VideoOptimizerError whose message is written for the editor, for
 * every reason a file can fail to convert. A stop arrives as one of those
 * too, and a stop that lands during an encode carries the message telling the
 * editor to convert the video by hand. A caller tells a stop from a failure
 * by its own signal, never by the error.
 */
export async function optimizeVideo(file, options = {}) {
    const {
        onProgress,
        onNotice,
        encoder = BROWSER_VIDEO_ENCODER,
        signal
    } = options;
    let webReadyVideo;
    try {
        webReadyVideo = await getWebReadyVideo(file, {
            onProgress,
            encoder,
            signal
        });
    } catch (conversionFailure) {
        if (conversionFailure instanceof VideoOptimizerError) {
            throw conversionFailure;
        }
        // A truncated file, an undecodable codec and an encoder that dies
        // part-way all surface as mediabunny's own errors, which name
        // internals the editor cannot act on.
        throw new VideoOptimizerError(UNEXPECTED_FAILURE_MESSAGE, {
            cause: conversionFailure
        });
    }

    // Outside the catch: a notice callback that throws is the caller's bug,
    // not a conversion that failed.
    if (onNotice && webReadyVideo.reducedEncodeNotice) {
        onNotice(webReadyVideo.reducedEncodeNotice);
    }
    return { blob: webReadyVideo.blob, name: webReadyVideo.name };
}

// webpack.config.js sets no output.library, so the init script cannot import
// this module from its own bundle and reads the API off window instead.
// The assignment also keeps webpack from tree-shaking an entry's exports away,
// which here would drop the encoder from the built file entirely.
window.springfieldVideoOptimizer = { VideoOptimizerError, optimizeVideo };
