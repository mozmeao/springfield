/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

const SCROLL_AMOUNT = 200;

function initBlogTopicsScroll(filter) {
    const list = filter.querySelector('.fl-blog-topics-list');
    const prevBtn = filter.querySelector('.fl-blog-topics-scroll-prev');
    const nextBtn = filter.querySelector('.fl-blog-topics-scroll-next');

    if (!list || !prevBtn || !nextBtn) return;

    function update() {
        const hasOverflow = list.scrollWidth > list.clientWidth;
        prevBtn.hidden = !hasOverflow;
        nextBtn.hidden = !hasOverflow;
        if (!hasOverflow) return;

        // scrollLeft runs from 0 to negative in right-to-left pages.
        const scrolled = Math.abs(list.scrollLeft);
        prevBtn.disabled = scrolled <= 1;
        nextBtn.disabled = scrolled + list.clientWidth >= list.scrollWidth - 1;
    }

    function scrollInline(amount) {
        const isRtl = getComputedStyle(list).direction === 'rtl';
        list.scrollBy({ left: isRtl ? -amount : amount, behavior: 'smooth' });
    }

    prevBtn.addEventListener('click', () => scrollInline(-SCROLL_AMOUNT));
    nextBtn.addEventListener('click', () => scrollInline(SCROLL_AMOUNT));

    list.addEventListener('scroll', update, { passive: true });

    const observer = new ResizeObserver(update);
    observer.observe(list);

    update();

    const selected = list.querySelector('.fl-tag-blog-topic.is-selected');
    if (selected) {
        const listRect = list.getBoundingClientRect();
        const selectedRect = selected.getBoundingClientRect();
        if (
            selectedRect.left < listRect.left ||
            selectedRect.right > listRect.right
        ) {
            list.scrollLeft +=
                selectedRect.left +
                selectedRect.width / 2 -
                (listRect.left + listRect.width / 2);
        }
    }
}

export default function setupBlogTopicsScroll() {
    document
        .querySelectorAll('.fl-blog-topics-filter')
        .forEach(initBlogTopicsScroll);
}
