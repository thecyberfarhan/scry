# scry

> A localhost/LAN awareness lab that shows what a browser gives up on one Allow or one login: location, device, camera, mic, credentials.

Social-engineering captures stay abstract to staff and students until they watch their own browser hand the data over. The tools that teach this best (Seeker, Hound, CamPhish, Zphisher) are built to be tunnelled at a stranger over the internet, which is also what makes them an attack kit rather than a training aid. scry reproduces the same captures faithfully, through the browser's own permission prompts, but binds to loopback or your LAN only and has no tunnelling built in. You get the realism that teaches, without a tool you can point at the public.

## At a glance

| | |
|---|---|
| Kind | Original |
| Status | Active |
| Language | Python |
| Requires | Python 3.10+, no dependencies |
| Skill area | Social engineering |
| Scope | Authorized testing only |
| License | MIT |

## Why

A phishing-awareness drill lands when the person sees the result: the map pin that appeared the instant they clicked "Allow", the password they just typed into a page that was not their company's. The existing tools show this, but they are designed around tunnelling to a remote victim, so they double as live attack kits and get pulled from GitHub for shipping real-brand login clones. scry is built for the other half of the job: an operator running an authorized exercise on their own machine or LAN, for interns, students, and staff. It keeps the realism, drops the parts that only make sense for aiming at strangers, and never fabricates a capture.

## What this shows

Written for someone deciding whether to interview me. Each point is backed by something in this repo:

- **The real capture surface, through the browser's own prompts.** Geolocation, device/browser fingerprint, camera frames, microphone clips, short video, and credentials, each gated by the native permission dialog with the recording indicator left on. See [`scry/client.js`](scry/client.js) and [`scry/server.py`](scry/server.py).
- **An honesty rule, enforced.** A denied or failed prompt is recorded as `denied` / `unavailable`, never guessed and never back-filled. See [`scry/capture.py`](scry/capture.py) and the test [`test_capture_records_and_honest_status`](tests/test_scry.py).
- **A working cloner and template system, the GoPhish way.** Clone a page you are authorized to test at runtime, or use the shipped fictional templates; no real-brand login pages ship in the repo. See [`scry/cloner.py`](scry/cloner.py) and [`scry/builtin_templates/`](scry/builtin_templates).
- **Loopback/LAN only, by construction.** It refuses to bind a public address and has no ngrok/cloudflared. See [`scry/netutil.py`](scry/netutil.py).
- **Operator control panel and CLI.** Create, start, pause, resume, stop, and reset attacks, a live capture feed, per-tool config, and a custom port, from a web dashboard or entirely from the terminal. See [`scry/control.py`](scry/control.py) and [`scry/cli.py`](scry/cli.py).
- **Tested and reportable.** 40 tests cover the honesty rule, cloner rewriting, pause gating, the control API, and reports; output exports as Markdown, JSON, and HTML. See [`tests/`](tests) and [`scry/report.py`](scry/report.py).

## Requirements

- Python 3.10 or newer
- No third-party packages; the standard library only
- A modern browser on the target device (geolocation and `getUserMedia` are used through their native prompts)
- Tested on Linux; the code is OS-independent

## Install

scry has zero dependencies outside the Python standard library.

### Arch Linux / EndeavourOS / CachyOS

All three share the Arch repos. `pipx` keeps scry in its own virtualenv:

```bash
sudo pacman -S python python-pipx
pipx install git+https://github.com/thecyberfarhan/scry
scry --version
```

**EndeavourOS / CachyOS note:** both ship `python` and `pipx` by default, so you
can skip the `pacman` line if they are already there. Everything else is
identical to plain Arch.

Or install from a clone:

```bash
git clone https://github.com/thecyberfarhan/scry
cd scry
pip install --user .
scry --version
```

### Kali Linux / Parrot OS

Kali and Parrot ship Python 3 and `pipx` out of the box:

```bash
pipx install git+https://github.com/thecyberfarhan/scry
scry --version
```

If `pipx` is missing (older Kali/Parrot installs):

```bash
sudo apt install pipx
pipx install git+https://github.com/thecyberfarhan/scry
```

Or from a clone:

```bash
git clone https://github.com/thecyberfarhan/scry
cd scry
pip install --break-system-packages .
scry --version
```

The `--break-system-packages` flag is needed on Kali/Parrot because they enforce
PEP 668. scry has no dependencies, so it will not break anything.

### macOS

```bash
brew install pipx   # or: python3 -m pip install --user pipx
pipx install git+https://github.com/thecyberfarhan/scry
scry --version
```

### Run it from your phone (Termux, no computer)

Because scry is pure standard-library Python, it runs straight from the
clone with nothing to compile or pip-install. On Android you only need
[Termux](https://termux.dev):

```bash
pkg install git
git clone https://github.com/thecyberfarhan/scry
cd scry
sh scripts/mobile-setup.sh   # installs python + tmux if missing
sh scripts/mobile-up.sh      # starts the control panel in a tmux session
```

`mobile-up.sh` runs the dashboard inside `tmux`, so it keeps running when you
switch apps. Open `http://127.0.0.1:8787` in your phone's browser and switch it
to **Desktop site**. The control panel is loopback-only; attacks you launch from
it can bind the LAN (`host = lan`) so a second device on the same network reaches
the lure. Re-attach to the logs with `tmux attach -t scry` (detach with
`Ctrl-b` then `d`); stop it with `tmux kill-session -t scry`.

The same two scripts work on any Linux or macOS box, handy for a throwaway VM.

## Upgrade

### pipx install (recommended)

```bash
pipx upgrade scry
```

### git clone

```bash
cd scry
git pull --ff-only
pip install .
```

### From the dashboard

The dashboard checks for updates on startup and shows the running version in the
sidebar footer (click it to re-check any time). When a newer version is on
`main`, an **Update** banner appears above the footer. Click it and scry runs the
right upgrade for how you installed it (`git pull`, `pipx upgrade`, or
`pip install --upgrade`) in a popup that streams the live log. When it finishes,
restart scry (Ctrl+C in its terminal, then run it again) to load the new version.
scry only ever pulls from its own GitHub repo; there is no telemetry and nothing
is auto-installed without you pressing the button.

## Usage

### Start the control panel

```bash
scry dashboard
```
Opens the operator dashboard on `http://127.0.0.1:8787` (loopback only). Create an attack, pick the tools and a port, and start it from the browser.

### Start it from your application menu (Linux)

```bash
scry desktop install
```
Adds **scry** and **Stop scry** to your application menu. **scry** launches the
dashboard in the background, opens it in your browser, and copies the link to
your clipboard; **Stop scry** shuts it down. `scry desktop remove` takes the
entries away. You can also use `scry start` / `scry stop` from a terminal.
Self-updates refresh the entries automatically; run `scry desktop install` once
after upgrading from an older version that predates this.

### Run one attack from the CLI

```bash
scry serve -a floor3-drill --geo --camera 2 --landing generic-sso
```
Serves the `generic-sso` page, requests geolocation and two camera frames, and streams every capture to the terminal.

### Clone a page you are authorized to test

```bash
scry clone https://portal.example.test --name portal
scry serve -a portal-drill --landing clone:portal
```
Clones the page into a reusable template, then serves it. Re-run `clone` to refresh it if the original changes.

The dashboard has a dedicated **Clones** page (sidebar) to do the same from the browser: paste a URL to clone it, then preview, re-clone, or remove each saved clone. A plain HTML login form clones best; pages that log in with JavaScript and tokens (Instagram, Google) are flagged as not capturable, since there is no real form to intercept.

For those JS/token logins, use the **Template library** (sidebar) instead: ready-made static login pages maintained by open-source tools. Browse them, preview one rendered, and import it with a click; it becomes a normal clone you can use as a landing page. Pages are fetched on demand from the source repo (nothing is vendored), and "Check for updates" flags any whose upstream has changed. These are static training replicas for authorized use only, so token/2FA logins still cannot be truly captured.

### Serve on the LAN

```bash
scry serve -a floor3-drill --host lan --port 8080 --geo --camera 1
```
Binds the machine's private LAN address so devices on the same network can reach it. A public address is refused.

### Keep a target on the page for media capture

```bash
scry serve -a lobby --camera 3 --audio 1 --lure video_url --lure-value https://www.youtube.com/embed/VIDEO_ID
```
Shows a video so the person stays while the camera/mic captures they granted run.

### Build a report

```bash
scry report -a floor3-drill
```
Writes `report.md`, `report.json`, and `report.html` into the attack's folder.

### Explore the offline example

```bash
scry --workspace examples/demo-workspace dashboard
```
Opens a pre-recorded sample attack (two participants, captured location and credentials) with no network and no live capture needed.

## Options

`scry serve` flags:

| Flag | What it does | Default |
|---|---|---|
| `-a, --attack` | Attack name (created or resumed) | required |
| `--host` | Bind host: `127.0.0.1`, `lan`, or a private address | `127.0.0.1` |
| `--port` | Port to serve on | `8080` |
| `--landing` | Template id, `clone:<name>`, or `lure` | `generic-sso` |
| `--geo` | Request geolocation | off |
| `--camera N` | Capture N camera frames | `0` |
| `--camera-interval S` | Seconds between frames | `3` |
| `--audio N` | Capture N microphone clips | `0` |
| `--audio-seconds S` | Seconds per clip | `5` |
| `--video N` | Capture N video bursts | `0` |
| `--video-seconds S` | Seconds per burst | `5` |
| `--request-mode` | `combined` (one media prompt) or `individual` | `combined` |
| `--no-device` | Skip the device fingerprint | off |
| `--no-creds` | Do not capture login-form submissions | off |
| `--lure` | `none`, `video_url`, `local_video`, `local_image`, `local_page` | `none` |
| `--lure-value` | URL or path for the lure content | none |
| `--redirect` | URL to send a target to after a credential submit | none |
| `--authorized-by`, `--scope`, `--note` | Optional authorization metadata for the report | none |

Other commands: `scry dashboard [--port]`, `scry clone <url> [--name]`, `scry clones`, `scry rmclone <name>`, `scry templates`, `scry attacks`, `scry report -a <name>`. `--workspace` (global) sets where attacks and clones are stored.

## Example output

The terminal console during a run:

```
scry
------------------------------------------------------------
attack   : floor3-drill
link     : http://127.0.0.1:8080/
template : generic-sso
tools    : device, geo, camera x2, creds  (combined prompts)
bound 127.0.0.1:8080 - no tunnel - Ctrl-C to stop

14:30:26 [e52fca25] connected  http://127.0.0.1:8080/
14:30:26 [e52fca25] device     Linux x86_64 | tz=Asia/Karachi
14:30:26 [e52fca25] prompt     geolocation -> denied
14:30:26 [e52fca25] geo        denied: User denied Geolocation
14:30:32 [e52fca25] creds      email=alice@northwind.example password=Winter2026!
```

## What it checks

| Module | What it captures | How |
|---|---|---|
| Recon / device | Connection IP and (behind a proxy) origin IP, user agent, platform, screen, timezone, languages, battery, connection | No prompt |
| Geolocation | Precise latitude/longitude, accuracy, and the nearest place name | Browser geolocation prompt |
| Camera | One or more still frames | `getUserMedia` prompt |
| Microphone | One or more audio clips | `getUserMedia` prompt |
| Video | Short audio+video bursts | `getUserMedia` prompt |
| Credentials | Submitted login-form fields | Login template or clone |

Every value is either captured or marked `denied` / `unavailable`. Nothing is inferred.

The control panel reads the raw captures into a short dossier per target. Two touches worth calling out:

- **Location.** The polished view shows the nearest place name (for example "Lahore, Punjab, Pakistan"), computed fully offline from a bundled GeoNames extract, as a link that opens the exact pin on a map. It never calls a geocoding service, so the target's position is not leaked to a third party, and it always reports how far the pin is from that place so you know how approximate it is. The raw latitude/longitude stays in the raw-JSON view.
- **Connection IP vs public IP.** The connection IP is the socket peer the capture server actually saw. If the request arrived through a reverse proxy or tunnel, the real origin IP is read from the `X-Forwarded-For` / `X-Real-IP` header and shown as the public IP; on a direct LAN hit there is no such header, so the dossier says plainly that the public IP is not observable without a tunnel. Nothing is guessed.

## How it works

scry serves a landing page (a fictional template, a clone, or a lure page) with a small capture script injected into it. The script uses the browser's own geolocation and `getUserMedia` APIs, so the target sees the native "Allow" prompt and the recording indicator behaves exactly as the browser drives it; scry does nothing to hide either. Results are POSTed back to the capture server, which runs on loopback or a private LAN address. The operator watches from a loopback-only control panel or the terminal. There is no tunnelling and no detection evasion, and a result is only ever recorded if the browser actually returned it.

## Comparison

| Tool | Focus | Internet-facing by default | Ships real-brand login pages | One tool for geo + cam + creds |
|---|---|---|---|---|
| **scry** | Awareness lab | No (loopback/LAN, no tunnel) | No (fictional templates + cloner) | Yes |
| Seeker / Hound | Geolocation + device | Yes (tunnels to a remote target) | n/a | No |
| CamPhish | Camera capture | Yes (tunnels) | n/a | No |
| Zphisher | Credential phishing | Yes (tunnels) | Yes | No |
| GoPhish | Full phishing-campaign framework | Yes (email + hosted landing + tracking) | No (cloner + editor) | No |

Use GoPhish instead when you are running a real, authorized external phishing campaign with email-sending infrastructure and tracking at scale. scry is a self-contained lab for showing the captures up close, not a campaign platform.

## Testing

```bash
python -m pytest
```

40 tests cover the capture honesty rule (denied stays denied), the cloner's URL rewriting and form detection, template injection, the capture server, pause gating (a paused attack serves nothing and records nothing), the control API (create / start / pause / resume / reset / stop / events / report), report generation in all three formats, and the version-compare logic. CI runs them on GitHub Actions across Python 3.10 to 3.13.

## Limitations

- Geolocation and camera/mic require the target to click "Allow". This is by design: there is no bypass, and the camera indicator is never hidden.
- Sites that log in through JavaScript and tokens rather than a form submit cannot be cloned faithfully; the cloner flags this, and a fictional template or a hand-built one is the better path for those.
- There is no email-sending or campaign tracking. For a real external campaign at scale, use GoPhish.
- LAN capture needs the target on the same network. There is no tunnel, on purpose.
- Captured audio/video format depends on the browser's available codecs.

## Responsible use

scry is for authorized training and testing only, on your own machine or LAN, against systems and people who have consented or that you have written permission to test. A one-time terms notice is shown on first run, and the authorizing party and scope can be recorded into the report. Do not deploy it against anyone who has not agreed to be tested.

## Credits

Offline place names come from a trimmed [GeoNames](https://www.geonames.org/) extract (`cities15000` and `admin1CodesASCII`), licensed CC BY 4.0. See the headers of `scry/data/*.tsv`.

## License

MIT. See [LICENSE](LICENSE).
