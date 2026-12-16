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
    encodeProbeClip
} from '../../../../media/js/cms/wagtailadmin-video-optimizer';

// Both engines encode these frames in under two seconds on a developer
// machine; the headroom covers a slower CI runner.
const ENCODE_TIMEOUT_MS = 180000;

describe('wagtailadmin-video-optimizer.js', function () {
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
            // Zero bits per second would mean the packets are empty: counted
            // by the container, but carrying no encoded pixels.
            expect(packetStats.averageBitrate).toBeGreaterThan(0);
        },
        ENCODE_TIMEOUT_MS
    );
});
