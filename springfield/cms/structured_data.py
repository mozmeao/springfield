# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Schema.org entities shared by the JSON-LD graphs of CMS pages.

Every page graph refers to these by `@id`, so search engines merge the copies on
different pages into one entity.
"""

ORGANIZATION_ID = "https://www.mozilla.org/#org"
BRAND_ID = "https://www.firefox.com/#brand"
WEBSITE_ID = "https://www.firefox.com/#website"
SOFTWARE_APPLICATION_ID = "https://www.firefox.com/#app"

WEBSITE_NODE = {
    "@type": "WebSite",
    "@id": WEBSITE_ID,
    "url": "https://www.firefox.com/",
    "name": "Firefox",
    "publisher": {"@id": ORGANIZATION_ID},
    "about": {"@id": BRAND_ID},
}

ORGANIZATION_NODE = {
    "@type": "Organization",
    "@id": ORGANIZATION_ID,
    "name": "Mozilla",
    "url": "https://www.mozilla.org",
    "logo": "https://www.firefox.com/media/img/logos/m24/lockup-black.svg",
    "description": "Mozilla is a global community working to make the internet open, accessible, and safe for everyone.",
    "brand": {"@id": BRAND_ID},
    "sameAs": [
        "https://en.wikipedia.org/wiki/Mozilla",
        "https://www.wikidata.org/wiki/Q9661",
        "https://x.com/mozilla",
        "https://github.com/mozilla",
        "https://www.youtube.com/user/Mozilla",
        "https://bsky.app/profile/mozilla.org",
    ],
}

BRAND_NODE = {
    "@type": "Brand",
    "@id": BRAND_ID,
    "name": "Firefox",
    "url": "https://www.firefox.com",
    "logo": "https://www.firefox.com/media/img/logos/firefox/firefox-logo.svg",
    "sameAs": [
        "https://en.wikipedia.org/wiki/Firefox",
        "https://www.wikidata.org/wiki/Q698",
        "https://x.com/firefox",
        "https://bsky.app/profile/firefox.com",
        "https://www.youtube.com/firefoxchannel",
        "https://www.reddit.com/r/firefox",
    ],
}

SOFTWARE_APPLICATION_NODE = {
    "@type": "SoftwareApplication",
    "@id": SOFTWARE_APPLICATION_ID,
    "name": "Firefox",
    "description": "Firefox is a fast, private web browser from Mozilla, available on Windows, macOS, Linux, iOS, and Android.",
    "brand": {"@id": BRAND_ID},
    "applicationCategory": "BrowserApplication",
    "operatingSystem": ["Windows", "macOS", "Linux", "iOS", "Android"],
    "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
    "publisher": {"@id": ORGANIZATION_ID},
}


def get_json_ld_node(json_ld_data: dict, node_type: str) -> dict:
    """The first node of `node_type` in a page's JSON-LD graph, for an override to modify."""
    return next(node for node in json_ld_data["@graph"] if node["@type"] == node_type)
