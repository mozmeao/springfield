/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/*
 * The content security policy blocks inline style attributes, so the aspect ratio
 * the server picked for a card grid's media reaches CSS through this property.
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
}
