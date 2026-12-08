/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

/* When an editor inserts a block that can also be a synced block, offers a
 * banner on it with a "Use a synced <type>" button. The button opens the synced block chooser
 * filtered to that type and replaces the new block with the chosen synced block.
 * The offer is withdrawn as soon as the editor edits the new block.
 */
(function () {
    'use strict';

    const SYNCED_BLOCK_NAME = 'synced_block';

    function swapForSyncedBlock(stream, child, chosen) {
        // Read the index now: other blocks may have moved while the chooser was open.
        const childIndex = stream.children.indexOf(child);
        if (childIndex === -1) {
            return;
        }
        // Insert before deleting so a failed insert leaves the original block in place.
        stream.insert(
            { type: SYNCED_BLOCK_NAME, value: chosen, id: child.id },
            childIndex
        );
        stream.deleteBlock(childIndex + 1);
    }

    function offerSwap(stream, child, blockType) {
        const blockLabel =
            stream.blockDef.childBlockDefsByName[blockType].meta.label;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'button button-small';
        button.textContent = `Use a synced ${blockLabel}`;
        const message = document.createElement('p');
        message.textContent = `Reuse a ${blockLabel} that's kept in one place and shown on many pages?`;
        const banner = document.createElement('div');
        banner.className = 'help-block help-info syncable-stream-block-offer';
        banner.append(message, button);

        // Wagtail fires no event when a block's content changes (pastes and toolbar
        // formatting in rich text, nested blocks added or moved), so compare its state.
        // shortcut: Draftail writes its state up to 250ms after an edit, so an edit made just
        // before a click can be missed; the fallback on the button prevents data loss.
        const initialState = JSON.stringify(child.getState());
        const isEdited = () =>
            JSON.stringify(child.getState()) !== initialState;

        const withdrawOffer = new AbortController();
        const removeOffer = () => {
            banner.remove();
            withdrawOffer.abort();
        };
        const removeOfferIfEdited = () => {
            if (isEdited()) {
                removeOffer();
            }
        };
        child.element.addEventListener('input', removeOffer, {
            signal: withdrawOffer.signal
        });
        child.element.addEventListener('change', removeOffer, {
            signal: withdrawOffer.signal
        });
        child.element.addEventListener('focusout', removeOfferIfEdited, {
            signal: withdrawOffer.signal
        });

        button.addEventListener('click', () => {
            // Never discard edits that the listeners above missed.
            if (isEdited()) {
                removeOffer();
                return;
            }
            stream.blockDef.childBlockDefsByName[
                SYNCED_BLOCK_NAME
            ].widget.openModal(
                (chosen) => swapForSyncedBlock(stream, child, chosen),
                { linkedFieldFilters: { block_type: blockType } }
            );
        });

        child.element.querySelector('.w-panel__content').prepend(banner);
    }

    class SyncableStreamBlockDefinition
        extends window.wagtailStreamField.blocks.StreamBlockDefinition
    {
        render(placeholder, prefix, initialState, initialError) {
            const stream = super.render(
                placeholder,
                prefix,
                initialState,
                initialError
            );
            // _onRequestInsert is Wagtail-private: if an upgrade renames it,
            // skip the offer rather than break the editor.
            if (typeof stream._onRequestInsert !== 'function') {
                return stream;
            }
            const insertFromPicker = stream._onRequestInsert.bind(stream);
            stream._onRequestInsert = (index, opts) => {
                insertFromPicker(index, opts);
                if (this.meta.syncableTypes.includes(opts.type)) {
                    offerSwap(stream, stream.children[index], opts.type);
                }
            };
            return stream;
        }
    }

    window.telepath.register(
        'springfield.cms.SyncableStreamBlock',
        SyncableStreamBlockDefinition
    );
})();
