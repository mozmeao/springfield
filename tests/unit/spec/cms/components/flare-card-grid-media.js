/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import setupCardGridMediaAlignment from '../../../../../media/js/cms/components/flare-card-grid-media.es6';

describe('flare-card-grid-media.es6.js', function () {
    let container;

    function addGrid(alignment) {
        container.innerHTML = `
            <div class="fl-card-grid" data-media-alignment="${alignment}" data-media-aspect-ratio="16 / 9">
                <div class="fl-card-top-media">
                    <div class="fl-video" data-aspect-ratio="9/16" style="aspect-ratio: 9/16"></div>
                </div>
            </div>
        `;
        return container.querySelector('.fl-card-grid');
    }

    beforeEach(function () {
        container = document.createElement('div');
        document.body.appendChild(container);
    });

    afterEach(function () {
        container.remove();
    });

    it('passes the grid aspect ratio to CSS', function () {
        const grid = addGrid('tallest');

        setupCardGridMediaAlignment();

        expect(
            grid.style.getPropertyValue('--fl-card-media-aspect-ratio')
        ).toBe('16 / 9');
    });

    it('moves a video aspect ratio to a custom property in "smallest" grids', function () {
        const video = addGrid('smallest').querySelector('.fl-video');

        setupCardGridMediaAlignment();

        expect(video.style.aspectRatio).toBe('');
        expect(video.style.getPropertyValue('--fl-video-aspect-ratio')).toBe(
            '9/16'
        );
    });

    it('keeps a video aspect ratio in "tallest" grids', function () {
        const video = addGrid('tallest').querySelector('.fl-video');

        setupCardGridMediaAlignment();

        expect(video.style.aspectRatio).toBe('9 / 16');
    });
});
