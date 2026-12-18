/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

'use strict';

module.exports = {
    // Resolved via require so pre-commit's isolated node env finds it (NODE_PATH).
    plugins: [require.resolve('prettier-plugin-css-order')],
    cssDeclarationSorterOrder: 'alphabetical',
    trailingComma: 'none',
    tabWidth: 4,
    semi: true,
    singleQuote: true
};
