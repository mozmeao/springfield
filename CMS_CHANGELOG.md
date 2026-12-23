## 2026-12-22

- A Smart Link outcome's Destination opens a screen in Firefox for desktop. The screen opens from the outcome page rather than straight away, so write that page for the moment before it opens, and so it stands on its own for everyone who never gets a screen, phones included.
- Added Smart Links, under a Smart Link Index page. A smart link resolves a click to the best place for whoever clicked it: a screen inside Firefox for someone on Firefox for desktop, and otherwise the smart link's own page, which is where you write what to tell everyone else. Each outcome is a smart link nested under its smart link, and carries either a Destination or the content to show. Which visitor gets which outcome is set in the User Routing tab, top to bottom, first match wins. Pause a smart link with the kill switch in that tab, or unpublish it. Nothing is cached, so a change takes effect on the next click.

## 2026-12-17

- Cards List has an "Image alignment" setting. When every card has full width media, the media line up so the card text starts at the same height. "Tallest image" (the default) leaves space above the shorter media; "Smallest image" crops the taller images to match the shortest one, keeping each image's focal point in view. Videos and animations are resized to that shape instead of cropped, so their play button and controls stay visible. A video left at the default aspect ratio counts as 17:20. The shape comes from the light mode desktop images, so dark mode images should have the same shape. Media on phones keep their own height.
- "Button Row" is now called "Buttons with Layout". Fields that hold buttons are called "Button" when they allow one and "Buttons" when they allow more: Section and Card Gallery's "Call to Action" is now "Button", Showcase's is now "Buttons", and the navigation's "CTA Button" is now "Button". Existing content was converted.

## 2026-12-16

- Card Gallery has a "Show To" setting, so it can be shown only to some visitors, like a Section or an Intro.

## 2026-12-15

- Added Heading to download pages. It replaces the "Download Firefox for" heading and its platform picker.
- Added "Show all Android download options" to Android download pages. Every visitor sees Google Play, Xiaomi GetApps, Huawei AppGallery and the APK link, not only visitors in China. A store only shows once its link is set.
- To make the 火狐 page for people moving off MozillaOnline (the old China-only Firefox), copy the Simplified Chinese Android download page under itself. Set the slug to `huohu` and tick "Show all Android download options".
- Browser Comparison Table on phones: with "Horizontal scroll", columns of plain text stay wide enough to read and the table scrolls sideways instead of breaking words. With "Stacked", every column looks the same: left-aligned, same-size logos, and the highlighted column's text no longer disappears. Plain-text values are a little smaller than the row titles.
- Showcase tabs on Free Form and article pages have less padding at the sides on phones, so their content gets more room.
- The text under a Button Row, at the end of a Tab, and under the Comparison and Browser Comparison tables is now called "Supporting text" in every block (it was "Help text", "Note" and "Fine print"). It allows the same short formatting as headings (bold, italic, links and the Firefox logo), so lists, headings, images and embeds can no longer be added to the Button Row's supporting text. Existing text was converted.

## 2026-12-14

- Image uploads are limited to 20 million pixels (width × height), so a 5000 × 4000 PNG reaches the limit. JPEGs can go up to 25 million pixels, so photos from 24-megapixel cameras and phones are accepted. WebPs are limited to 12 million pixels, because they take more memory to resize. For an animated GIF every frame counts, so a 1000 × 1000 GIF can have at most 20 frames. SVGs have no pixel limit. The upload help text now suggests using a WebM video in an Animation block instead of an animated GIF.
- "Icon position" on buttons, nav links and tags, and the Roadmap button's icon position, now offer "Before text" and "After text". Existing buttons were converted and their icons stay on the same side. In right-to-left languages, "Before text" means the icon comes first in reading order.
- The Roadmap "Learn more" button now shows its arrow icon.

## 2026-12-11

- On Free Form 2026 and What's New 2026 pages, the page's main heading must come before any other heading. Only blocks that show no headings, such as a Notification, Rich Text without headings or a Button Row, can go above the first block with a heading. Saving is refused when a Sliding Carousel, Cards List, Topic List, Line Cards, Resources, Banner Snippet, Rich Text with headings, or a block whose heading is left blank sits above it. The check runs when you publish, not when you save a draft. The check runs from the upper content into the main content.

## 2026-12-08

- On Free Form 2026 pages, a newly added Comparison Table, Cards List or Section shows a banner offering to reuse a Synced Block instead. The "Use a Synced …" button opens the Synced Block chooser showing only Synced Blocks of that type, and replaces the new block with the one you pick. The banner disappears once you start editing the block.

## 2026-12-07

- Pages have a Regular or Compact type scale. Page headings (the page title, section headings and rich-text headings) are smaller on Compact; card, form and other component headings look the same on both. Free Form pages have a "Type scale" setting on the Settings tab, Regular by default. Enterprise-themed pages, What's New pages, blog pages, article index and article detail pages, contact pages, roadmap pages, the Smart Window explainer and the Flare docs index always use Compact.
- The first heading on a page uses the large Display size, as before, except banners, which use the page heading size. In an intro with media beside the heading, Display steps down to the page heading size on wide screens, where the media sits beside it.
- Rich-text headings use the same size as other page headings at that level, so a rich-text H2 is now larger and condensed.

## 2026-12-04

- New "Media" library in the sidebar for videos. Upload a WebM video there, or straight from a Video or Animation block, instead of asking a developer to add the file to assets.mozilla.net.
    - The Video and Animation blocks have an "Uploaded Video" / "Uploaded Animation" field to choose a video from Media. Fill in either this field or the URL field, not both.
    - A video must be a real WebM file of 5 MB or less.
    - In the Video block, an uploaded video needs a Poster image, the same as an assets.mozilla.net video.
    - If "Media" is missing from your sidebar, your group needs the Media permissions. Ask an admin.
- Contact pages with a Basket form id have a "Basket setup" button next to that field. It opens step-by-step instructions for setting up the form in the basket admin, with copy buttons for the form id, a route name and a field map built from the page's form fields. The values come from the last saved version of the page.

## 2026-12-01

- Added Settings → API tokens, for creating tokens for Wagtail's page API. The API is off unless the `WAGTAIL_API_ENABLED` switch is on, and a token can only do what its owner can do in the CMS.

## 2026-12-02

- Partner downloads have a "When there's no build for the visitor" choice. "Show a message" is the default and keeps today's behaviour; "Download Firefox straight away" is for partners whose build is only for attribution.

## 2026-12-01

- Added Settings → API tokens, for creating tokens for Wagtail's page API. The API is off unless the `WAGTAIL_API_ENABLED` switch is on, and a token can only do what its owner can do in the CMS.
- Smart Window pages show the "Try Smart Window" button in the UK. The "Show Smart Window button" option is now "US, Canada, France, and UK only", and pages already using it include UK visitors from when this deploys.

## 2026-11-30

- Carousel and Sliding Carousel blocks have an Anchor ID in their Settings, so a button with an Anchor link can jump to them.
- Icon pickers have a full-colour Proton VPN logo, next to the Brave, Chrome, Edge, Opera and Safari logos.

## 2026-11-25

- Free Form pages can use Tabs in a Showcase's Media, as the referral and share pages do. Give each tab a Browser comparison table to compare Firefox with more browsers than one table fits. Free Form tabs don't offer Referral controls or Impact dashboard, which only work on referral pages.
- On phones, a tab with an icon shows only its icon, on every page with tabs. Tabs without an icon keep their name.

## 2026-11-24

- New "Synced blocks" snippet: one Comparison Table, Cards List or Section that you edit once and place on many Free Form 2026 pages with the "Synced Block" block. Publishing the snippet updates every page that uses it, and pages show the snippet's published translation for their language, falling back to English. Saving a page fails if a synced block is unpublished or uses an anchor ID already taken on the page. The snippet listing shows how many pages use each synced block, in any language. A synced block can't be deleted while pages use it, and deleting a translation warns that its pages will fall back to another language.
- The "Enable marketing attribution" checkbox on the Promote tab (Free Form, Home and Smart Window pages) is now a "Marketing attribution" setting with three options: Disabled, Enabled (always promoted), and Enabled only with ?promoted=1. Pages that had the checkbox ticked are set to Enabled (always promoted).
- "Enabled only with ?promoted=1" shows the opt-out checkbox and consent banner only to visitors whose URL has `?promoted=1`, and keeps the page in search results. Paid links to these pages must add `?promoted=1`. It's the only option allowed on the site's homepage.

## 2026-11-23

- The video block's Poster image is optional for YouTube videos. Leave it empty and, when you save, the video's YouTube thumbnail is added to the "YouTube Thumbnails" image collection and filled in as the poster. If you change the video URL, the thumbnail changes with it. Choose your own image to use that instead. assets.mozilla.net videos still need a poster image.
- Drafts save with an incomplete video block. The poster is checked when you publish.
- The Code block has a Language field. Pick a programming language to colour the code and show its name above it; leave it on Plain text for no colours. Every Code block has a Copy button and an optional Caption.
- Set Language to Prompt or Model output to show an AI prompt or reply. These wrap long lines, and their text is sent for translation; code isn't.

## 2026-11-19

- Article pages (features, compare and more) have an optional Hero, which replaces the page title and article image with an Intro, and optional Landing sections between the hero and the Article text. Landing sections need a hero, and Article text is now optional.
- On article pages, the Content tab now holds only page content, in page order. Internal title and Index Page Settings moved to the Settings tab, and the article image and its variants are one collapsible group.
- Article pages have an optional Closing CTA (one Banner or Kit Banner) after the article text, and a Pre-footer group on the Settings tab to hide the pre-footer or change its image.
- In dark mode, article text sits in a darker section.
- Every field that sets where a QR code points is now called "QR Code URL", with the same help text: the QR Code block, Mobile Store Button / QR Code, Home Kit Banner, QR Code Modal Button, the Banner, QR Code and Floating QR Code snippets, and the page-level "Override QR Code URL". If you leave off `https://` it is added when you save, `http://` is changed to `https://`, and `tel:`, `mailto:` and `sms:` links are kept as they are. Anything else, like plain text, shows an error.

## 2026-11-17

- UI Tour buttons have an "Open Preferences - About (Firefox Updates)" action, which opens `about:preferences#about`.

## 2026-11-09

- Generated QR codes now use rounded dots and corners with the Firefox logo in the middle, matching the designed QR images.
- Fixed the QR Code block, which encoded the wrong value instead of its QR Code Data.
- Download pages directly under the download index have a User Routing tab. Rules send visitors from chosen countries to a download page nested under it; everyone else, search engines included, sees the page unchanged. Rules need at least one country condition, and the kill switch in Options pauses them. Routing stays off until the `user_routing` switch is on.

## 2026-11-05
- When a page's English text is edited after it has been translated, the translation editor's "Previous translations" panel shows the previous translation for that text, so it can be read and reused instead of retyped.

## 2026-11-04
- Wagtail upgraded from 7.4 to 8.1. The page editor's Checks panel now shows the page's meta title and description, with their lengths measured against search engine limits. Moving or renaming a draft page no longer creates a redirect; live pages still do.

## 2026-11-02
- Comparison Result label now uses Fluent-translated Yes/No/Limited text

## 2026-10-29

- Share Firefox pages have "Show Navigation CTA" and "Show Pre-Footer" checkboxes on the Settings tab. Both are off by default.
- The Sharing Links block has a "Show URL" checkbox in its settings. It's on by default, so existing blocks keep showing the URL above the buttons; turn it off to show only the buttons.

## 2026-10-26

- The Sharing Links block can be added to a Banner's content.

## 2026-10-21

- Blog articles have an "Exclude from RSS" checkbox on the Settings tab. It keeps the article out of the blog's RSS feeds; the article still shows on the blog. Translations follow after Sync translated pages and publish.
- Blog article slugs can't be `all`, `topics` or `feed`, which are reserved for blog pages.

## 2026-10-20

- Blog index: when it has no featured articles and no article sections, the page lists every article in its language instead, 10 per page. Used for the German and French blog homes.
- Added the Sharing Links block: copy link, email and QR code buttons for one URL. It is available in Section, Featured Image Section, Media + Content and Two-Column Card blocks.
- Added Partner downloads (Snippets → Partner downloads): set up a partner's Firefox builds for firefox.com/get/?p=<link name>, with a Test links panel to check each download before publishing.
- Added Buttons below to the Kit Intro: an optional second row of buttons under the first row and its privacy notice.
- Added the Video Modal Button, which opens a YouTube video in a modal and starts playing it. It's offered wherever UI Tour buttons are, and in the HomePage intro.

## 2026-10-07

- Added this changelog, available from the Flare Docs page.
