# Changelog

All notable changes to scry are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). The dashboard reads
this file to show you what changed after an update.

## [Unreleased]

## [0.9.4] - 2026-12-29
### Added
- Library bulk actions: "Re-import all" refreshes every imported template in
  place (re-downloading and re-applying the current sanitizer), and "Remove all"
  clears every library import at once. Both leave your own manually-cloned sites
  untouched.
### Fixed
- Fixed a dashboard bug where a bulk action (import all, check for updates) could
  leave its request body unread and corrupt the next request on the same
  connection, showing a stray 501 error in the console.

## [0.9.3] - 2026-12-29
### Added
- Independent fork mirrors join the fetch chain: a template now downloads from
  GitHub raw, then the jsDelivr CDN, then independent zphisher forks, so imports
  keep working even if the original repository is taken down or offline.
### Changed
- Template cards are redesigned around their state: an un-imported card leads
  with Import, an imported card shows a green check in its header and offers
  Preview and Remove. Switching between the two crossfades in place.
- Preview on an un-imported template downloads it and opens the page in one
  click (no second click needed).
### Fixed
- Imported login fields are held read-only until focused, so the browser cannot
  autofill the operator's own saved credentials into a template during a demo;
  the field becomes editable the instant it is clicked.
### Added
- "Import all" on the Template library imports every template at once.
### Changed
- Re-import and update are now atomic: the new snapshot is built aside and only
  swapped in once it succeeds, so a failed or broken update never replaces a
  working template.
- Fetching falls back to the jsDelivr CDN mirror when GitHub raw is unavailable,
  so imports keep working if one host is down or blocked. (Already-imported
  templates are local snapshots and don't depend on any host.)
### Fixed
- The "Imported" badge is a clean aligned label instead of a misrendered pill.

## [0.9.1] - 2026-12-29
### Changed
- Importing a template now downloads the page and all its assets once into a
  local folder (in parallel, so it is quick); preview and live attacks serve
  everything from those local files and never re-fetch. This makes the imported
  pages render reliably and work offline. All templates are back.
- Imported login pages render with empty fields and autofill disabled, so the
  operator's own saved credentials never appear during a demo.
### Fixed
- "Check for updates" no longer blanks the library; it updates in place.
- Subtle fade/hover animation on the template and clone cards.

## [0.9.0] - 2026-12-29
### Added
- A "Restart now" button on the update popup: it restarts scry in place to load
  the new version and reloads the page when it is back, so you never touch the
  terminal. A GET /api/ping (version + boot id) backs the reload.
### Changed
- Template library is curated to pages that actually render as a self-contained
  static copy; ones that pull their layout from a third-party CDN were removed.
- Imported templates now open their local copy on preview (instant), and any
  pre-filled values on the login fields are stripped so forms render empty.
### Fixed
- The Template library no longer flickered/re-rendered on the live poll.

## [0.8.1] - 2026-12-29
### Changed
- The cloner now follows `<meta http-equiv="refresh">` redirects to the real
  login page, and when a page is a JavaScript app with no real form it says so
  and points you to the Template library for a static replica.

## [0.8.0] - 2026-12-29
### Added
- A Template library (sidebar): browse ready-made login pages from open-source
  tools, filter by source, preview them rendered, and import one with a click.
  An imported page becomes a normal clone you can use as a landing page.
- "Check for updates" on the library flags imported templates whose upstream
  page has changed, so you can re-import the latest.

## [0.7.0] - 2026-12-29
### Added
- Keyboard shortcuts are shown inline (an `N` hint on New attack); the sidebar
  collapses with `[`.
- This changelog, surfaced in the dashboard: a "What's new" panel on the
  version, and an automatic note the first time you open a new version.
### Changed
- Redesigned the sidebar: the collapse toggle now lives in the logo header,
  hover is a quiet highlight, the collapsed rail is icon-only with tooltips, and
  the active item gets an accent bar.
- The footer spaces the status and version apart instead of crowding the left.
### Removed
- The "Shortcuts & about" overlay. Four shortcuts did not need a whole panel,
  and the version/install/binding lines it showed were already visible.

## [0.6.0] - 2026-12-28
### Added
- A dedicated Clones page: clone a URL, then preview, re-clone, or remove each
  saved clone, with a badge showing whether it has a capturable password form.
### Fixed
- The live poll no longer re-renders non-attack views, which had reset the
  Clones and New-attack screens and cleared what you were typing.

## [0.5.0] - 2026-12-28
### Added
- Linux application-menu entries: `scry desktop install` adds "scry" (start) and
  "Stop scry". `scry start` / `scry stop` run the dashboard in the background,
  open it in the browser, and copy the link to the clipboard.

## [0.4.0] - 2026-12-28
### Added
- A scannable QR code for the capture link (the QR button on a running attack),
  generated by a dependency-free encoder so a phone on the same network can scan
  straight to it.

## [0.3.0] - 2026-12-28
### Changed
- The Update button now actually performs the update and streams the live log in
  a popup, instead of only printing the command to run. It detects how scry was
  installed (git / pipx / pip) and runs the right one.

## [0.2.0] - 2026-12-28
### Added
- Preset-based New attack flow (camera, audio, video, location, credentials,
  everything, custom) and install docs for Arch/EndeavourOS/CachyOS and
  Kali/Parrot.
### Changed
- Reworked the dashboard: cooler palette, roomier forms, a centered content
  column, and a full visual refresh.

## [0.1.0] - 2026-12-27
### Added
- First public release: loopback-only control panel and CLI; capture of
  geolocation, device fingerprint, camera, microphone, video, and credentials
  for authorized training; a site cloner; offline reverse geocoding; and
  report export (Markdown / JSON / HTML).

[Unreleased]: https://github.com/thecyberfarhan/scry/compare/v0.9.2...HEAD
[0.9.2]: https://github.com/thecyberfarhan/scry/releases/tag/v0.9.2
[0.9.1]: https://github.com/thecyberfarhan/scry/releases/tag/v0.9.1
[0.9.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.9.0
[0.8.1]: https://github.com/thecyberfarhan/scry/releases/tag/v0.8.1
[0.8.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.8.0
[0.7.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.7.0
[0.6.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.6.0
[0.5.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.5.0
[0.4.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.4.0
[0.3.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.3.0
[0.2.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.2.0
[0.1.0]: https://github.com/thecyberfarhan/scry/releases/tag/v0.1.0
