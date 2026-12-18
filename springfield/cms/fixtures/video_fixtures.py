# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from springfield.cms.fixtures.base_fixtures import get_placeholder_images


def get_video_variants():
    placeholder_images = get_placeholder_images()
    poster_id = placeholder_images.image.id
    return {
        "youtube": {
            "type": "video",
            "value": {
                "source": [
                    {
                        "type": "youtube",
                        "value": {
                            "video_url": "https://www.youtube.com/watch?v=F-nFQryDB0s&list=PLFlAJDI87Jg3WeEerUpaKQNaYoDlIwPbG",
                            "poster": poster_id,
                        },
                        "id": "8f0c6ea3-3d8e-4a1e-9f4d-21b7a2c5e101",
                    }
                ],
                "alt": "Describe the video here.",
            },
            "id": "5d272340-402a-4f4c-9a4f-b4c308207452",
        },
        "cdn": {
            "type": "video",
            "value": {
                "source": [
                    {
                        "type": "asset_link",
                        "value": {"video_url": "https://assets.mozilla.net/video/red-pandas.webm", "poster": poster_id},
                        "id": "8f0c6ea3-3d8e-4a1e-9f4d-21b7a2c5e102",
                    }
                ],
                "alt": "Describe the video here.",
            },
            "id": "5bd338e8-aa03-4a03-8506-68124b4ad724",
        },
        "animation": {
            "type": "animation",
            "value": {
                "source": [
                    {
                        "type": "asset_link",
                        "value": {"video_url": "https://assets.mozilla.net/video/red-pandas.webm", "poster": poster_id},
                        "id": "8f0c6ea3-3d8e-4a1e-9f4d-21b7a2c5e103",
                    }
                ],
                "alt": "Describe the video here.",
                "playback": "autoplay_loop",
            },
            "id": "36a5f8ee-f971-4498-9ede-d74e89e83b1d",
        },
        "animation_autoplay_once": {
            "type": "animation",
            "value": {
                "source": [
                    {
                        "type": "asset_link",
                        "value": {"video_url": "https://assets.mozilla.net/video/red-pandas.webm", "poster": poster_id},
                        "id": "8f0c6ea3-3d8e-4a1e-9f4d-21b7a2c5e104",
                    }
                ],
                "alt": "Describe the video here.",
                "playback": "autoplay_once",
            },
            "id": "2b4aa347-6c38-4d2b-88df-dfbff095ad45",
        },
    }
