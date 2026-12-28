/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

'use strict';

const { defineConfig } = require('@playwright/test');
const baseConfig = require('./playwright.config');
const { CMS_ADMIN_STORAGE_STATE } = require('./cms/cms-admin-session');

/* These specs sign in to the CMS admin. Putting the signed-in storage state in
 * the default config's `use` block would run every other spec signed in too. */
function getSignedInProject(projectName) {
    const project = baseConfig.projects.find(
        (candidate) => candidate.name === projectName
    );
    return {
        ...project,
        dependencies: ['setup'],
        use: { ...project.use, storageState: CMS_ADMIN_STORAGE_STATE }
    };
}

module.exports = defineConfig({
    ...baseConfig,
    /* These specs sit outside `specs/`, which the default config collects.
     * That config sets up no signed-in session, so collecting them there fails every one. */
    testDir: './cms',
    /* Playwright empties outputDir when a run starts, and the default suite writes to
     * `test-results/`. Sharing it would delete one suite's traces when the other runs. */
    outputDir: './test-results/cms',
    /* A software video encode takes the machine the Django server runs on. */
    workers: 2,
    /* `playwright.config.js` sets `retries: 2` on CI, which would make up to 27 runs here. At the
     * three-minute cap, 2 workers run those in 14 rounds, about 42 minutes of the job's budget.
     * Not 0, because `trace: 'on-first-retry'` writes a trace only on a retry. */
    retries: process.env.CI ? 1 : 0,
    projects: [
        { name: 'setup', testMatch: /.*\.setup\.js/ },
        getSignedInProject('chromium'),
        getSignedInProject('firefox'),
        getSignedInProject('webkit')
    ]
});
