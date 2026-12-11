/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

function initTopicListSidebar() {
    // A positive threshold ensures updates when a section
    // approaches zero visibility at the viewport boundary.
    const visibilityThreshold = 0.001;

    const observer = new IntersectionObserver(
        (entries) => {
            entries.forEach((entry) => {
                const id = entry.target.getAttribute('id');
                if (entry.intersectionRatio >= visibilityThreshold) {
                    // try/catch because it errors if there's no matching selector
                    try {
                        document
                            .querySelector(
                                `.fl-topic-list-sidebar li a[href="#${id}"]`
                            )
                            .parentElement.classList.add('current');
                        return true;
                    } catch (e) {
                        return false;
                    }
                } else {
                    // try/catch because it errors if there's no matching selector
                    try {
                        document
                            .querySelector(
                                `.fl-topic-list-sidebar li a[href="#${id}"]`
                            )
                            .parentElement.classList.remove('current');
                        return true;
                    } catch (e) {
                        return false;
                    }
                }
            });
        },
        {
            threshold: visibilityThreshold
        }
    );

    document.querySelectorAll('.fl-topic').forEach((section) => {
        observer.observe(section);
    });
}

export default function setupTopicListSidebar() {
    initTopicListSidebar();
}
