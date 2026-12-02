/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

import setupTopicListSidebar from 'media/js/cms/components/flare-topic-list-sidebar.es6.js';

describe('Flare topic list sidebar', function () {
    let fixture;
    let observerCallback;
    let section;
    let navigationItem;

    beforeEach(function () {
        fixture = document.createElement('div');
        fixture.innerHTML = `
            <nav class="fl-topic-list-sidebar">
                <ul>
                    <li><a href="#test-topic">Topic</a></li>
                </ul>
            </nav>
            <section class="fl-topic" id="test-topic">
                Topic content
            </section>
        `;

        document.body.appendChild(fixture);

        section = fixture.querySelector('section');
        navigationItem = fixture.querySelector('li');

        spyOn(window, 'IntersectionObserver').and.callFake(function (callback) {
            observerCallback = callback;

            return {
                observe: jasmine.createSpy('observe')
            };
        });

        setupTopicListSidebar();
    });

    afterEach(function () {
        fixture.remove();
    });

    it('observes a positive visibility threshold', function () {
        expect(window.IntersectionObserver).toHaveBeenCalledWith(
            jasmine.any(Function),
            jasmine.objectContaining({
                threshold: 0.001
            })
        );
    });

    it('highlights a visible section', function () {
        observerCallback([
            {
                target: section,
                intersectionRatio: 0.5
            }
        ]);

        expect(navigationItem.classList.contains('current')).toBe(true);
    });

    it('removes highlighting when a section is barely visible', function () {
        navigationItem.classList.add('current');

        observerCallback([
            {
                target: section,
                intersectionRatio: 0.0005
            }
        ]);

        expect(navigationItem.classList.contains('current')).toBe(false);
    });

    it('removes highlighting when a section is not visible', function () {
        navigationItem.classList.add('current');

        observerCallback([
            {
                target: section,
                intersectionRatio: 0
            }
        ]);

        expect(navigationItem.classList.contains('current')).toBe(false);
    });
});
