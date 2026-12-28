/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

'use strict';

const { test: setup, expect } = require('@playwright/test');
const { CMS_ADMIN_STORAGE_STATE } = require('./cms-admin-session');

const CMS_ADMIN_USERNAME = process.env.CMS_ADMIN_USERNAME || 'playwright';
const CMS_ADMIN_PASSWORD = process.env.CMS_ADMIN_PASSWORD || 'playwright';

setup('sign in to the CMS admin', async ({ page }) => {
    // The login POST carries a CSRF token, so the form is filled in rather
    // than a session cookie forged, which would need the signing key.
    await page.goto('/cms-admin/login/');
    await page.locator('#id_username').fill(CMS_ADMIN_USERNAME);
    await page.locator('#id_password').fill(CMS_ADMIN_PASSWORD);
    await page.locator('form button[type="submit"]').click();

    await page.waitForURL(/\/cms-admin\/$/);
    await expect(page.locator('.sidebar')).toBeAttached();

    await page.context().storageState({ path: CMS_ADMIN_STORAGE_STATE });
});
