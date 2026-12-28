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
    /* The default suite writes to `test-results/`, and Playwright empties outputDir when a run
     * starts. Sharing it would delete that suite's traces before CI uploads them. */
    outputDir: './test-results/cms',
    /* A software video encode takes the machine the Django server runs on. */
    workers: 2,
    /* `playwright.config.js` sets `retries: 2` on CI, which at three minutes per encode lets the
     * 9 runs here (3 tests across 3 browser projects) outlast the CI job's own timeout, and a
     * timeout cancels the job rather than failing it, so nothing is uploaded.
     * 1 rather than 0 because `trace: 'on-first-retry'` writes a trace only on a retry. */
    retries: process.env.CI ? 1 : 0,
    projects: [
        { name: 'setup', testMatch: /.*\.setup\.js/ },
        getSignedInProject('chromium'),
        getSignedInProject('firefox'),
        getSignedInProject('webkit')
    ]
});
