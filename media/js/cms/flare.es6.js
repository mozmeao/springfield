/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import setupAnimations from './components/flare-animations.es6';
import setupFlareDropdown from './components/flare-dropdown.es6';
import setupFocalPoints from './components/flare-focal-point.es6';
import setupCardGridMediaAlignment from './components/flare-card-grid-media.es6';
import setupCarousels from './components/flare-carousel.es6';
import setupCopyToClipboardButtons from './components/flare-copy-to-clipboard.es6';
import setupDialogs, { initDialogs } from './components/flare-dialogs.es6';
import setupDownloadDropdown from './components/flare-download-dropdown.es6';
import setupConditionalDisplay from './components/flare-conditional-display.es6';
import setupLastVisibleBanner from './components/flare-last-visible-banner.es6';
import setupNewsletter from './components/flare-newsletter.es6';
import setupNotificationClose from './components/flare-notification-close.es6';
import setupQRCodeSnippet from './components/flare-qr-code-snippet.es6';
import setupScrollingCardGrid from './components/flare-scrolling-card-grid.es6';
import { setupSetAsDefault } from './components/flare-set-as-default.es6';
import setupSlidingCarousels from './components/flare-sliding-carousel.es6';
import setupRoadmap from './components/flare-roadmap.es6';
import setupTabs from './components/flare-tabs.es6';
import setupBrowserTabs from './components/flare-browser-tabs.es6';
import setupTopicListSidebar from './components/flare-topic-list-sidebar.es6';
import setupTypewriter, { typewriter } from './components/flare-typewriter.es6';
import setupVideo from './components/flare-video.es6';
import setupVideoModals from './components/flare-video-modal.es6';
import setupPencilBanners from './components/flare-pencil-banner.es6';
import setupContactForms from './components/flare-contact-form.es6';

// Create namespace
if (typeof window.cms === 'undefined') {
    window.cms = {};
}

window.cms.Flare = { typewriter, initDialogs };

function setupComponents() {
    setupFlareDropdown();
    setupNewsletter();
    setupNotificationClose();
    setupVideo();
    setupAnimations();
    setupDownloadDropdown();
    setupQRCodeSnippet();
    setupRoadmap();
    // Browser auto-selection runs on the instances setupTabs() returns, and
    // only affects tablists whose tabs declare a browser.
    setupBrowserTabs(setupTabs());
    setupTopicListSidebar();
    setupTypewriter();
    setupDialogs();
    setupVideoModals();
    setupCarousels();
    setupScrollingCardGrid();
    setupCardGridMediaAlignment();
    setupFocalPoints();
    setupCopyToClipboardButtons();
    setupConditionalDisplay();
    setupSlidingCarousels();
    setupSetAsDefault();
    setupLastVisibleBanner();
    setupPencilBanners();
    setupContactForms();
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', setupComponents);
} else {
    setupComponents();
}
