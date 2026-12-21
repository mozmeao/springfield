/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/*
 * The content security policy blocks inline style attributes, so the aspect ratio
 * the server picked for a card grid's media reaches CSS through this property.
 *
 * "Smallest image" grids resize videos and animations to that ratio instead of
 * cropping them, so their play button and player controls stay visible.
 * flare-video.es6.js sets an editor-chosen ratio as an inline aspect-ratio,
 * which CSS cannot override, so it is moved to a custom property that the
 * card CSS uses on phones.
 * This must run after setupVideo().
 */
export default function setupCardGridMediaAlignment() {
    document
        .querySelectorAll('.fl-card-grid[data-media-aspect-ratio]')
        .forEach(function (grid) {
            grid.style.setProperty(
                '--fl-card-media-aspect-ratio',
                grid.getAttribute('data-media-aspect-ratio')
            );
        });

    document
        .querySelectorAll(
            '.fl-card-grid[data-media-alignment="smallest"] .fl-card-top-media .fl-video[data-aspect-ratio]'
        )
        .forEach(function (video) {
            video.style.removeProperty('aspect-ratio');
            video.style.setProperty(
                '--fl-video-aspect-ratio',
                video.getAttribute('data-aspect-ratio')
            );
        });
}
