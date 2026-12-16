/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

function showUITourElements() {
    'use strict';
    const prefersReducedMotion = window.matchMedia(
        '(prefers-reduced-motion: reduce)'
    ).matches;
    const uiTourElements = document.querySelectorAll('.ui-tour');

    if (prefersReducedMotion) {
        // Show immediately without transition.
        uiTourElements.forEach((element) => {
            element.classList.remove('is-hidden');
        });
        return;
    }

    // Fade in: make visible at zero opacity, trigger one reflow,
    // then transition to full opacity.
    uiTourElements.forEach((element) => {
        element.style.opacity = '0';
        element.style.transition = 'opacity 0.3s ease';
        element.classList.remove('is-hidden');
    });
    // Single reflow to commit the opacity: 0 state before animating.
    document.body.offsetHeight;
    uiTourElements.forEach((element) => {
        element.style.opacity = '1';
    });
}

function init() {
    'use strict';
    Mozilla.UITour.ping(() => {
        showUITourElements();
        // Find any buttons that should open a new tab.
        const openNewTabButtons = document.querySelectorAll(
            '.ui-tour-open-new-tab'
        );
        // Clicking any of the openNewTabButtons should open a new tab.
        openNewTabButtons.forEach((button) => {
            // Add an event listener to the button.
            button.addEventListener(
                'click',
                (e) => {
                    e.preventDefault();

                    Mozilla.UITour.showNewTab();
                },
                false
            );

            // If the button exists in a .fl-card-expand-link element, then the
            // link is meant to expand to the entire .fl-card, so we add the
            // same event listener to that element.
            const card = button.closest('.fl-card-expand-link');
            if (card) {
                card.addEventListener(
                    'click',
                    (e) => {
                        e.preventDefault();

                        Mozilla.UITour.showNewTab();
                    },
                    false
                );
            }
        });

        // Find any buttons that should open a new tab with the customization panel.
        const openNewTabCustomizeButtons = document.querySelectorAll(
            '.ui-tour-open-new-tab-customize'
        );

        Mozilla.UITour.getConfiguration('appinfo', (data) => {
            if (data && data.version && parseFloat(data.version) < 157) {
                openNewTabCustomizeButtons.forEach((button) => {
                    const wrapper = button.closest('.ui-tour');
                    if (wrapper) {
                        wrapper.classList.add('is-hidden');
                    }
                });
                return;
            } else {
                // Clicking any of the openNewTabCustomizeButtons should open a new tab
                // with the customization panel.
                openNewTabCustomizeButtons.forEach((button) => {
                    button.addEventListener(
                        'click',
                        (e) => {
                            e.preventDefault();

                            Mozilla.UITour.showHome('customize');
                        },
                        false
                    );

                    // If the button exists in a .fl-card-expand-link element, then the
                    // link is meant to expand to the entire .fl-card, so we add the
                    // same event listener to that element.
                    const card = button.closest('.fl-card-expand-link');
                    if (card) {
                        card.addEventListener(
                            'click',
                            (e) => {
                                e.preventDefault();

                                Mozilla.UITour.showHome('customize');
                            },
                            false
                        );
                    }
                });
            }
        });

        // Find any buttons that should open about:newtab with the widgets
        // customization panel (about:newtab#customize-widgets).
        const openNewTabWidgetsButtons = document.querySelectorAll(
            '.ui-tour-open-new-tab-customize-widgets'
        );

        if (openNewTabWidgetsButtons.length) {
            Mozilla.UITour.getConfiguration('appinfo', (data) => {
                // The widgets panel (about:newtab#customize-widgets) ships in Firefox 160.
                if (data && data.version && parseFloat(data.version) < 160) {
                    openNewTabWidgetsButtons.forEach((button) => {
                        const wrapper = button.closest('.ui-tour');
                        if (wrapper) {
                            wrapper.classList.add('is-hidden');
                        }
                    });
                    return;
                }

                openNewTabWidgetsButtons.forEach((button) => {
                    const clickTarget =
                        button.closest('.fl-card-expand-link') || button;
                    clickTarget.addEventListener(
                        'click',
                        (e) => {
                            e.preventDefault();

                            Mozilla.UITour.showNewTab('customize-widgets');
                        },
                        false
                    );
                });
            });
        }

        // Find any buttons that should open about:preferences to any of the panes.
        const openPreferencesButtons = document.querySelectorAll(
            '[class*="ui-tour-open-about-preferences"]'
        );
        // Clicking any of the openPreferencesButtons should open the about:preferences to a
        // particular pane (if no specific pane is specified, then open without specifying a pane).
        openPreferencesButtons.forEach((button) => {
            // Find the class that starts with "ui-tour-open-about-preferences-"
            const classList = Array.from(button.classList);
            const preferencesClass = classList.find((cls) =>
                cls.startsWith('ui-tour-open-about-preferences-')
            );
            // Extract the pane name (the part after "ui-tour-open-about-preferences-")
            const pane = preferencesClass
                ? preferencesClass.replace(
                      'ui-tour-open-about-preferences-',
                      ''
                  )
                : null;

            // Add an event listener to the button.
            button.addEventListener(
                'click',
                (e) => {
                    e.preventDefault();

                    // Open preferences to the relevant pane.
                    if (pane === null) {
                        Mozilla.UITour.openPreferences();
                    } else {
                        Mozilla.UITour.openPreferences(pane);
                    }
                },
                false
            );
            // If the button exists in a .fl-card-expand-link element, then the
            // link is meant to expand to the entire .fl-card, so we add the
            // same event listener to that element.
            const card = button.closest('.fl-card-expand-link');
            if (card) {
                card.addEventListener(
                    'click',
                    (e) => {
                        e.preventDefault();

                        // Open preferences to the relevant pane.
                        if (pane === null) {
                            Mozilla.UITour.openPreferences();
                        } else {
                            Mozilla.UITour.openPreferences(pane);
                        }
                    },
                    false
                );
            }
        });

        // Find any buttons that should open the protections report.
        const openProtectionsReportButtons = document.querySelectorAll(
            '.ui-tour-open-protections-report'
        );
        // Clicking any of the openProtectionsReportButtons should open the protections report.
        openProtectionsReportButtons.forEach((button) => {
            // Make sure that the window has a protection report datalayer.
            if (typeof window.dataLayer === 'undefined') {
                window.dataLayer = [];
            }
            window.dataLayer.push({
                event: 'widget_action',
                type: 'protection report',
                action: 'open',
                label: 'View your dashboard'
            });

            // Add an event listener to the button.
            button.addEventListener(
                'click',
                (e) => {
                    e.preventDefault();

                    // Show the protections report.
                    Mozilla.UITour.showProtectionReport();
                },
                false
            );
            // If the button exists in a .fl-card-expand-link element, then the
            // link is meant to expand to the entire .fl-card, so we add the
            // same event listener to that element.
            const card = button.closest('.fl-card-expand-link');
            if (card) {
                card.addEventListener(
                    'click',
                    (e) => {
                        e.preventDefault();

                        // Show the protections report.
                        Mozilla.UITour.showProtectionReport();
                    },
                    false
                );
            }
        });

        // Find any buttons that should pin Firefox to the taskbar.
        const pinToTaskbarButtons = document.querySelectorAll(
            '.ui-tour-pin-to-taskbar'
        );
        if (pinToTaskbarButtons.length) {
            Mozilla.UITour.getConfiguration('appinfo', (data) => {
                if (!data.needsPin) {
                    pinToTaskbarButtons.forEach((button) => {
                        const wrapper = button.closest('.ui-tour');
                        if (wrapper) {
                            wrapper.classList.add('is-hidden');
                        }
                    });
                    return;
                }

                pinToTaskbarButtons.forEach((button) => {
                    button.addEventListener(
                        'click',
                        (e) => {
                            e.preventDefault();
                            e.stopPropagation();

                            Mozilla.UITour.pinToTaskbar();
                        },
                        false
                    );

                    const card = button.closest('.fl-card-expand-link');
                    if (card) {
                        card.addEventListener(
                            'click',
                            (e) => {
                                e.preventDefault();

                                Mozilla.UITour.pinToTaskbar();
                            },
                            false
                        );
                    }
                });
            });
        }

        // Find any buttons that should set the New Tab wallpaper named in their
        // data-wallpaper attribute.
        const setNewtabWallpaperButtons = document.querySelectorAll(
            '.ui-tour-set-newtab-wallpaper'
        );
        if (setNewtabWallpaperButtons.length) {
            Mozilla.UITour.getConfiguration('appinfo', (data) => {
                // setNewtabWallpaper available in Firefox 157 or higher
                if (data && data.version && parseFloat(data.version) < 157) {
                    setNewtabWallpaperButtons.forEach((button) => {
                        const wrapper = button.closest('.ui-tour');
                        if (wrapper) {
                            wrapper.classList.add('is-hidden');
                        }
                    });
                    return;
                }

                setNewtabWallpaperButtons.forEach((button) => {
                    const wallpaper = button.dataset.wallpaper;

                    // Open the customization panel after setting the wallpaper so the
                    // user sees the result. This replaces the current tab.
                    const setWallpaperAndShowCustomize = () => {
                        Mozilla.UITour.setNewtabWallpaper(wallpaper);
                        Mozilla.UITour.showHome('customize');
                    };

                    button.addEventListener(
                        'click',
                        (e) => {
                            e.preventDefault();
                            e.stopPropagation();

                            setWallpaperAndShowCustomize();
                        },
                        false
                    );

                    const card = button.closest('.fl-card-expand-link');
                    if (card) {
                        card.addEventListener(
                            'click',
                            (e) => {
                                e.preventDefault();

                                setWallpaperAndShowCustomize();
                            },
                            false
                        );
                    }
                });
            });
        }

        // Find any buttons that should set the treatment tag named in their
        // data-treatment-tag-name attribute. Firefox stores it in the
        // browser.uitour.treatment.<name> pref, which messaging can observe.
        // Each click stores a new random value so the pref always changes.
        const setTreatmentTagButtons = document.querySelectorAll(
            '.ui-tour-set-treatment-tag'
        );
        setTreatmentTagButtons.forEach((button) => {
            const name = button.dataset.treatmentTagName;

            // Listen on the card when the button expands to fill one, so a
            // click on the button sets the tag once rather than twice.
            const clickTarget =
                button.closest('.fl-card-expand-link') || button;
            clickTarget.addEventListener(
                'click',
                (e) => {
                    e.preventDefault();

                    Mozilla.UITour.setTreatmentTag(name, crypto.randomUUID());
                },
                false
            );
        });

        // Find any buttons that should open the Firefox toolbar panel named in
        // their data-panel-id attribute, anchored to the widget in data-widget-id.
        const showPanelButtons = document.querySelectorAll(
            '.ui-tour-show-panel'
        );
        if (showPanelButtons.length) {
            Mozilla.UITour.getConfiguration('appinfo', (data) => {
                // showPanel ships in Firefox 164.
                if (data && data.version && parseFloat(data.version) < 164) {
                    showPanelButtons.forEach((button) => {
                        const wrapper = button.closest('.ui-tour');
                        if (wrapper) {
                            wrapper.classList.add('is-hidden');
                        }
                    });
                    return;
                }

                showPanelButtons.forEach((button) => {
                    const { panelId, widgetId } = button.dataset;

                    // Listen on the card when the button expands to fill one, so a
                    // click on the button opens the panel once rather than twice.
                    const clickTarget =
                        button.closest('.fl-card-expand-link') || button;
                    clickTarget.addEventListener(
                        'click',
                        (e) => {
                            e.preventDefault();

                            // A widget the user removed from the toolbar has no
                            // anchor, so the panel opens from the app menu instead.
                            Mozilla.UITour.showPanel(panelId, {
                                widgetId,
                                fallbackToAppMenu: true
                            });
                        },
                        false
                    );
                });
            });
        }

        // Find any openSmartWindowButtons that should open the  Firefox Accounts sign-in flow for the AI Window feature.
        const openSmartWindowButtons = document.querySelectorAll(
            '.ui-tour-open-smart-window'
        );
        // Clicking any of the openSmartWindowButtons should open the Firefox Accounts sign-in flow for the AI Window feature.
        openSmartWindowButtons.forEach((button) => {
            // Make sure that the window has a dataLayer.
            if (typeof window.dataLayer === 'undefined') {
                window.dataLayer = [];
            }

            const nextURL = button.dataset.nextUrl || null;

            // Add an event listener to the button.
            button.addEventListener(
                'click',
                (e) => {
                    e.preventDefault();

                    // Show the Firefox Accounts sign-in flow for the AI Window feature.
                    Mozilla.UITour.showFirefoxAccountsForAIWindow();

                    if (nextURL) {
                        window.location.href = nextURL;
                    }
                },
                false
            );
            // If the button exists in a .fl-card-expand-link element, then the
            // link is meant to expand to the entire .fl-card, so we add the
            // same event listener to that element.
            const card = button.closest('.fl-card-expand-link');
            if (card) {
                card.addEventListener(
                    'click',
                    (e) => {
                        e.preventDefault();

                        // Show the Firefox Accounts sign-in flow for the AI Window feature.
                        Mozilla.UITour.showFirefoxAccountsForAIWindow();

                        if (nextURL) {
                            window.location.href = nextURL;
                        }
                    },
                    false
                );
            }
        });
    });
}

if (
    typeof window.Mozilla.Client !== 'undefined' &&
    typeof window.Mozilla.UITour !== 'undefined' &&
    window.Mozilla.Client.isFirefoxDesktop
) {
    init();
}
