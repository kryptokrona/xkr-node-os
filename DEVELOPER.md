# XKR Node OS: developer guide

How the node OS works inside, and how to build, publish and test it. For what it is and what it does, see the [README](README.md).

## What the owner does
1. Plug in Ethernet and power.
2. Scan the QR code on the paper card in the box, or open the address printed under it, `https://xkr-xxxxxx.local`. Each node names itself after its unit id on first boot (unit `XKR-PYA3VN` is `xkr-pya3vn.local`), so two nodes on one network don't clash.
3. The browser warns about the certificate once. That is expected, because the certificate is unique to the unit and made by the node itself; choose to continue. The box card and the README on the SD card's XKRCONF drive both say so.
4. Choose a password.
5. A short guide follows, one question per page in plain words: public or private node, the Hugin relay and p2pool, where rewards go, the light, and automatic updates. It ends with how to connect a wallet. Everything can be changed later in Settings, and the guide can be skipped.

The panel then shows sync status, peers, temperature and storage. It can:
- switch between public and private node; a private node shows a wallet invite as a QR code
- turn the Hugin relay on or off and set its reward address
- set LED colour and brightness
- show update status, check now, install, and turn automatic xkr updates on or off (on by default)
- restart, reboot or shut down the node
- change the password
- turn on SSH (key only)
- factory reset

**Forgot the password:** put an empty file named `RESET` on the card's small `XKRCONF` drive (it shows up on any computer) and boot again. The password and settings are removed, the blockchain stays, and the panel asks for a new password.

## Security and regulations (UK PSTI, EU RED / EN 18031, CA SB-327)
- **No default passwords.** The owner chooses the panel password on first visit; until then the panel only offers setup. (PSTI and EN 18031 accept a password the user defines.) The trade-off: on a fresh or reset node, whoever opens the panel first on the local network sets the password.
- **Login protection.** The panel password is scrypt-hashed. Failed attempts are throttled after 3 tries, up to 5 minutes. Sessions are HttpOnly + SameSite=Strict cookies, and state-changing requests must carry the `X-XKR` header.
- **Local network only (panel and SSH).** The panel answers only private, loopback and link-local addresses, and nftables keeps 80/443/22 LAN-only even if someone forwards them by mistake.
- **Node and p2pool open, owner decides.** In public mode xkrd listens on 0.0.0.0, and the firewall accepts these ports from anywhere. The owner chooses what the internet can reach by forwarding ports on the router:

  | Port | Service |
  |---|---|
  | 11897 | peers |
  | 11898 | wallet RPC |
  | 3333 | p2pool stratum, for miners |
  | 37889 | p2pool sidechain |

  An optional "Public name" (dynamic DNS) is added as `--rpc-allowed-host`, because xkrd checks the `Host` header; plain IP addresses always work. Private mode keeps RPC on 127.0.0.1 and uses the invite instead. p2pool has its own switch, which defaults to on for the Pi 5 and off for the 1 GB Zero 3.
- **Locked accounts.** Every Linux account is password-locked. SSH is off and key-only, for user `xkr-admin`.
- **Nothing shared between units.** Machine-id, SSH host keys, TLS certificate and node identity are created on first boot. The chain snapshot carries only `chain.redb`.
- **Least privilege.** xkrd runs as `xkr` under strict systemd sandboxing, with RPC on 127.0.0.1 in private mode. The panel runs as `xkr-panel` and reaches root only through `xkr-admin`, a fixed list of commands that checks every input again.
- **Updates.** The OS installs Debian security fixes by itself, and xkrd updates are signed (Ed25519), checked by SHA-256, protected against downgrades and rolled back if they fail. See [Updates](#updates).
- **Still to do for compliance:**
  - a published vulnerability-disclosure contact and a stated support period (PSTI/CRA)
  - the GPL-3.0 source: done for the panel (System links to this repository, the xkr source and the licence). Put the same links in the box or on the product page.
  - the CE/UKCA paperwork

## When xkrd crashes or hangs
- **Crash, kill or unexpected exit:** systemd starts xkrd again after 10 seconds (`Restart=always`, no start limit). `systemctl stop` (updates, factory reset, shutdown) still stops it.
- **Hang** (running, but not answering): `xkr-health.timer` asks xkrd's `/status` every 2 minutes, with a 20 s timeout. After 3 misses in a row (about 6 minutes) it restarts xkrd. It leaves xkrd alone while an update runs (`/run/xkr-update.lock`), in its first 5 minutes after a start, and for up to 3 hours if it has not answered since that start: after a power cut xkrd reads the whole database first, and a restart would begin that again. After a long sync xkrd repacks its database and answers `/status` with an error 500 that says so; that counts as an answer. Meanwhile the panel shows the step from xkrd's log (`node_work`), and restarts, settings that need one, and updates are refused.
- Meanwhile every page of the panel says what it is doing (restarting, starting, checking the database: 47 %). The light pulses amber, and during a check it fills like a progress bar. The database is crash-safe.
- **Memory on 1 GB boards:** `xkr-firstboot` makes a 1 GB swap file on the card (`/var/xkr-swap`) and turns off compressed swap in memory, which took memory from xkrd when it needed it most. `xkrd.service` sets a low swappiness to spare the card, and allocator limits (`MALLOC_*`), without which xkrd grew past 800 MB while it synced.
- **Sync estimate:** the panel goes by the work left, not the number of blocks: `panel/sync-work.json`, made by `dev/sync-work.py` from a node with the whole chain. Remake it now and then; without it every block counts the same.

## Mining with spare power (opt-in)
Off by default. The owner turns it on in Settings → Mining. It mines only into this node's own p2pool, never into an outside pool.

- **Miner:** `xkr-miner` from the xkrd release (`/opt/xkr/current/xkr-miner`), in stratum mode against xkrd's p2pool at `127.0.0.1:3333`. xkrd's p2pool pays every miner on it to the node's payout address, so mining needs p2pool on and a reward address. The panel and `xkr-admin apply-mining` both refuse otherwise, and refuse to turn p2pool off or clear the address while mining is on.
- **Login:** the unit's host name plus a fixed share difficulty of 3000 (`xkr-pya3vn+3000`). p2pool's auto-difficulty would start at 500 000, days per share on this CPU.
- **Threads:** 1 by default, at most half the cores (2 on both boards).
- **Memory, bare minimum:** nothing runs next to the miner.
  - `xkr-miner.service` is `xkr-miner` itself. It keeps only its hash scratchpads (256 KB per thread), uses a single-thread async runtime, and gets `MALLOC_ARENA_MAX=1`.
  - Its status line (`--log-json`, every 10 s) goes to `/run/xkr-miner.out` in RAM; the guard reads the newest line and empties the file each run, so it stays a few hundred bytes. Only warnings and errors reach the journal, so it adds no SD-card writes.
  - It is capped at `MemoryHigh=24M` and `MemoryMax=32M`, with no swap. Lower the caps once real use is measured on a Nano (`systemctl status xkr-miner` shows its memory).
- **The node comes first:**
  - the miner runs at the idle CPU class, the idle I/O class and nice 19, and is the first thing the kernel kills when memory runs out
  - `xkr-miner-guard.timer` runs `usr/local/sbin/xkr-miner-guard` every 20 s, a Python run of about 30 ms that holds no memory in between
  - the guard freezes the miner with systemd's cgroup freezer (no CPU used, resumes instantly, nothing restarts) while the node is not synchronized, while xkrd's p2pool or its stratum is not running, or at 70 °C and above (it thaws below 62 °C)
  - the miner can only reach localhost
- **Status:** the guard writes `/run/xkr-miner.state`: state, reason, temperature, and the miner's own hashrate and accepted/rejected shares from its status line. It shows an error when a running miner stops reporting for 45 s. xkrd's `/status` totals (`stratum_hashrate`, `stratum_miners`) count every miner on the stratum, and a public node opens the stratum to the network, so they are not used for this board's figures. Only p2pool-chain shares (`shares_found`) come from xkrd, labelled as the node's (all its miners' on a public node). The panel shows them in Settings and on the Node page.
- **Earnings:** a Cortex-A53 earns very little. The panel says so, and presents mining as supporting the network rather than income.
- **On the Nano:** p2pool is off by default, so turning on mining also means turning on p2pool. Measured on a 4 GB Zero 3 (2026-12-06): with p2pool on, xkrd stays near 100 MB, and about 200 MB while a wallet resyncs 40 000 blocks; the whole board peaked at 370 MB.
- **Factory reset:** this turns mining off.

## Updates
Nodes keep themselves current. The owner doesn't have to do anything.

### Operating system (automatic)
- Every day, Debian's security fixes, stable updates and point releases install on their own (`unattended-upgrades`, origins in `build/chroot-setup.sh`).
- Services that use an updated library are restarted right away (`needrestart`).
- If a package needs a reboot, the node reboots at 04:30, about a minute offline. Until then the panel shows "restart pending", with a Reboot button.
- **Not automatic:** the board vendor's packages (Armbian on the Nano: kernel, device tree, bootloader). A bad bootloader update can leave a node that no longer boots, and the owner would have to reflash the card. These change only with a new, tested image.

### xkrd (automatic, signed)
- `xkr-update.timer` checks once a night, at a random time between 02:00 and 06:00, so not every node updates at once. A node that was off checks after boot. The owner can also press **Check now**.
- The node fetches `$UPDATE_BASE/$CHANNEL/manifest.json` and its `.sig` (`/etc/xkr-node/update.conf`). It checks:
  - the Ed25519 signature, against `update-pub.pem` in the image
  - the target (aarch64)
  - `seq`: a manifest older than one the node has already seen is refused, so a replayed old manifest can't downgrade it
- **Auto-update on** (the default): the new xkrd is downloaded and checked against the manifest's SHA-256 and the archive's own `SHA256SUMS`, then started. If it isn't answering within 5 minutes, the node goes back to the old version. That version is then remembered, so the nightly run doesn't retry it; the owner can still install it from the panel.
- **Auto-update off:** the panel only shows that an update is available.
- What the panel shows comes from `/var/lib/xkr-node/update-state.json`, which `xkr-admin` writes on every check.

### Node software (the panel, scripts and services; signed)
Everything in `rootfs/` updates the same way, through a `node` part in the same signed manifest:
```json
"node": {"version": "1.2.0", "url": "https://github.com/…/releases/download/stable/xkr-node-1.2.0.tar.gz", "sha256": "…", "notes": "…"}
```
- The node compares it with `/etc/xkr-node/node-version` (written by `build-image.sh` and `install-existing.sh`). The panel shows it under **System › Node software**, and the nightly run installs it when automatic updates are on, after any xkrd update.
- The install runs on its own (`systemd-run --unit=xkr-node-update`) from a copy of `xkr-admin` in `/run`, because the panel restarts during it and `xkr-admin` itself may be replaced. The panel page asks every 3 s how it went, then reloads.
- Before anything is written, the package is checked:
  - only node files: `etc/systemd/system/`, `etc/xkr-node/`, the sudoers and nftables files, avahi, udev, sshd drop-in, `usr/local/lib/xkr-node/`, `usr/local/sbin/xkr-*`
  - never what each machine keeps as its own: `board.env`, `update.conf`, `update-pub.pem`, `xkrd.env`, `miner.env`, `tls/`, the version files
  - plain files only (no links); scripts and Python must parse, `visudo -c` and `nft -c` must pass, the panel must be there
- Machines set up with `install-existing.sh` (`XKR_KEEP_SSH=1`) keep their SSH: the sshd drop-in is left out and the firewall keeps port 22 open.
- Every replaced file is backed up first (`/var/lib/xkr-node-update/backup.tar`, plus the list of added files). Then systemd is reloaded, and the firewall, avahi, the LED service and any changed running unit are restarted; the panel always is. If the panel doesn't answer within 90 s, or a restarted xkrd isn't healthy, the old files come back and the version is remembered as failed (the nightly run skips it; the owner can still install it).

### Releasing from GitHub
Updates are published from the repository's **Actions** tab: **Release › Run workflow**. Choose:
- **kind:** `node` (this repository: panel, scripts, services) or `xkrd` (an official [kryptokrona/xkr](https://github.com/kryptokrona/xkr) release)
- **version:** for node software, a new version such as `2026.12.10`; for xkrd, the tag without `v`
- **channel:** `beta` first (your own test nodes), then the same version again to `stable`
- **notes:** one or two sentences; the panel shows them next to Install

The workflow (`.github/workflows/release.yml`) runs `publish-node.sh` or `publish-update.sh` on GitHub, signs with the key in the `release` environment, uploads to the channel's release, and tags a node release as `node-<version>`. The very first release on a channel must be an xkrd one: the node part is added to an existing manifest.

**Who can release = who can ship code to every node.** The signing key is a GitHub secret, so the `release` environment must be protected. One-time setup:
1. On a computer you trust, outside the repository: `producer/sign-release.sh keygen`. This makes `update-key.pem` (private) and `update-pub.pem`.
2. Commit `update-pub.pem` as `producer/update-pub.pem`. Images (`build-image.sh`) and install bundles take it from there; a node update can never replace it.
3. Repository **Settings › Environments › New environment** `release`:
   - **Required reviewers:** yourself (every release waits for your approval)
   - **Deployment branches:** `main` only
4. Store the private key in that environment, then move `update-key.pem` to an offline backup (a USB stick in a drawer). Without it no node can ever be updated again, short of reflashing.
   ```bash
   gh secret set UPDATE_SIGNING_KEY --env release --repo kryptokrona/xkr-node-os < update-key.pem
   ```
Org owners of `kryptokrona` can change environments and secrets too; they are trusted with releases as much as you are.

### Publishing from a laptop (the same scripts, by hand)
1. **Once:** `producer/sign-release.sh keygen`. Keep `update-key.pem` offline, and build images with `--update-key update-pub.pem`.
2. **Once:** pick the public GitHub repository whose releases hold the manifests and packages (this repository's own releases work: nodes download without logging in). Put it in `producer/publish.conf` (`UPDATE_REPO`) and in `rootfs/etc/xkr-node/update.conf` (`UPDATE_BASE`). Log in with `gh auth login`.
3. **Per release**, test first:
   ```bash
   producer/publish-update.sh 1.0.0-alpha-2 --channel beta --notes "What changed"
   ```
   It downloads the official release archive and `SHA256SUMS` from github.com/kryptokrona/xkr, checks both, and signs a manifest that points at the official download (nothing is re-hosted). It then uploads `manifest.json` and its `.sig` to the release `beta`. Units with `CHANNEL=beta` in `update.conf` (your own test nodes) pick it up. Press Check now on one and install.
4. When it runs well, release it to everyone:
   ```bash
   producer/publish-update.sh 1.0.0-alpha-2
   ```
   `--dry-run` does everything except the upload, and leaves the signed manifest in `out/publish-dry-run/`.
5. **Node software**, the same way: beta first, then everyone.
   ```bash
   producer/publish-node.sh 1.2.0 --channel beta --notes "What changed"
   producer/publish-node.sh 1.2.0
   ```
   It builds the panel, packs `rootfs/` (`tools/make-node-update.sh`, without `update.conf`), and checks that the scripts parse. It then adds the `node` part to the channel's current manifest (whose signature it checks first), signs it with a new `seq`, and uploads the package before the manifest. `publish-update.sh` keeps the `node` part when it publishes xkrd, and `publish-node.sh` keeps the xkrd part. `--from DIR` takes the current manifest from a folder instead of the release.

## Layout
```
boards/            pi5.env, zero3.env: base image kind, root size, DB cache, LED driver + count
rootfs/            files copied into the image
  etc/systemd/system/  xkrd, xkr-firstboot, xkr-panel, xkr-led, xkr-update (.service + nightly .timer), xkr-health (.service + .timer), xkr-bootstrap, xkr-factory-test, xkr-miner + xkr-miner-guard (.service + .timer; off until the owner turns mining on)
  etc/nftables.conf, etc/sudoers.d/xkr-panel, etc/ssh/sshd_config.d, etc/avahi/services
  usr/local/sbin/      xkr-firstboot (first boot + RESET), xkr-admin (root helper), xkr-health (restarts a hung xkrd), xkr-miner-guard (pauses the miner), xkr-bootstrap (fetches the chain), xkr-factory-test (burn-in)
  usr/local/lib/xkr-node/panel/  server.py (Python stdlib only) + static/ (built from panel-ui/, committed)
  usr/local/lib/xkr-node/led.py  NeoPixel LEDs, RGB (WS2812B) or RGBW (SK6812, Nano): Adafruit PIO driver on the Pi 5, stdlib SPI on the Zero 3
build/pi5-led-requirements.txt   Adafruit Pi 5 NeoPixel driver, pinned by hash (installed in /opt/xkr-led)
build/             build-image.sh (Linux), chroot-setup.sh, fetch-inputs.sh (pinned base image + xkr release), boot-test.sh (boots an image in QEMU)
producer/          make-snapshot.sh, make_cards.py, unit_card.py (+ card.conf, assets/), station.py (factory test station), sign-release.sh, publish-update.sh, publish-node.sh (+ publish.conf)
tools/             install-existing.sh + make-install-bundle.sh (a Debian machine already running a node), make-node-update.sh
dev/               run-dev.sh, mock_xkrd.py, fake-admin.sh, fake-journal.sh, api-test.sh
panel-ui/          the panel's source: Svelte 5 + shadcn-svelte, styled like Aesir and the xkr desktop app
```

Card layout (MBR). Root is fixed at 6 GiB, and XKRDATA is last so first boot grows it to fill the card:

| Board | Partitions |
|---|---|
| Pi 5 | boot FAT, root ext4, XKRCONF FAT 64 MiB, XKRDATA ext4 (`/var/lib/xkr`) |
| Zero 3 | (u-boot), root ext4, XKRCONF FAT 64 MiB, XKRDATA ext4 |

## Installing on a machine that already runs Debian
For a node you already run by hand on Debian 13 (arm64), such as a Raspberry Pi 4: `tools/install-existing.sh` sets it up the way an image is set up, and moves the running node into it. The chain, Hugin identity and peers move along, so nothing syncs again.

```
tools/make-install-bundle.sh            # on the laptop, after building the panel; copy the .tar.gz over
sudo ./install-existing.sh --owner alice --release ~/xkr-v1.0.0-aarch64-unknown-linux-gnu \
     --data ~/.xkr --tmux node --payout SEKR… --public-name mynode.example.org
sudo ./install-existing.sh --rollback   # back to the hand-started node
sudo ./install-existing.sh --upgrade    # later: newer panel, scripts and services from a new bundle
```

- **The same as an image:** the users, xkrd as a service from `/opt/xkr`, the panel on 80/443, `xkr-admin` behind sudo, the health check and update timer, the miner units, the firewall, journald limits, unattended security updates with a 04:30 reboot when needed, avahi, a TLS certificate and a unit id.
- **Not the same:** people already use the machine, so passwords, accounts, SSH and the host name stay. `board.env` gets `XKR_KEEP_SSH=1`: the panel's SSH switch and factory reset only touch the `xkr-admin` key, and the firewall lets SSH in from anywhere as before. No partitions are touched, so a RESET file can't be used. The LED strip stays off unless `--led` is given.
- **Moving the node:** it stops the old xkrd (Ctrl-C in its tmux session) and waits up to 2 minutes. Then it moves the data folder to `/var/lib/xkr` (the same filesystem, so the move is instant). Wallet files in the release folder are not copied.

## Producing cards
Do steps 1–3 on a Linux ARM64 machine. A Pi 5 with a USB SSD is ideal: it builds natively with no qemu, and can run the reference node that makes the snapshot. On an x86 Linux machine, install `qemu-user-static binfmt-support`. A Mac can do only step 4.

1. **Reference node:** a synced `xkrd` running the same release you ship.
2. **Snapshot** (about 20 GB, takes minutes):
   ```bash
   producer/make-snapshot.sh --data-dir /var/lib/xkr --xkrd /opt/xkr/current/xkrd --service xkrd --out snapshot
   ```
   It stops the node, compacts the database, runs `db verify-state` against the built-in state hashes and copies only `chain.redb`. It records height and SHA-256 in `snapshot.json`.
3. **Image** (one per board and release):
   ```bash
   sudo build/build-image.sh --board zero3 --base Armbian_…_Orangepizero3_trixie_current_minimal.img.xz --xkr xkr-1.0.0-alpha-aarch64-unknown-linux-gnu.tar.gz --sums SHA256SUMS --uboot-deb uboot.deb --snapshot snapshot --update-key update-pub.pem
   ```
   `build/fetch-inputs.sh zero3 1.0.0-alpha in/` downloads the pinned base image, the xkr release and the Nano's bootloader package.
   The xkr archive is checked against the release `SHA256SUMS` and against its own internal checksums.

   **Or an image without the chain** (small, quick to write, buildable anywhere): leave out `--snapshot`. The node then fetches the chain on first start (see *Chain bootstrap* below). `--bootstrap-url https://…/snapshot` sets the image's default source.
4. **Cards** (Mac or Linux). Each card takes about 10–18 minutes; several readers on a hub write in parallel:
   ```bash
   python3 producer/make_cards.py --image out/xkr-node-zero3-2026.11.27.img --board zero3
   ```
   - Without `--image` it takes the newest image published on GitHub, downloads it once, checks it and keeps it in `~/.xkr-station/images` until a newer one is out.
   - Only removable disks between 28 and 140 GB are accepted, and you retype the disk name before anything is written.
   - After writing, the script puts a unit id on the card's XKRCONF partition. It saves an A6 paper card for the box to `production/cards/<unit>.html` and logs the unit in `production/units.csv`. There is no label on the case: the CE mark and WEEE bin are moulded into its underside, and the card carries everything else.
   - The box card is two-sided and looks like the panel. Front: a thank-you, the QR code and address of that unit's panel, and four setup steps. Back: the browser warning, the password reset, power and care, the CE and WEEE marks (official artwork in `producer/assets/`), the maker's name and address, the radio bands and power, and links to the declaration of conformity and the GPL source.
   - Before the first batch, fill in the company details on the test station's Settings page (saved in `producer/card.conf`, not in git). Anything missing prints on the card as `[SET …]`.
   - `python3 producer/unit_card.py --sample --board zero3` writes a preview without touching an SD card.
   - Print it from the browser at 100 % (no "fit to page") on A6, two-sided, turned over the long edge. The test station can also print four to an A4 sheet.
   - `--verify` reads the card back to catch fake-capacity cards.
   - `brew install qrencode` (or `apt install qrencode`) is needed for the QR code on the box card. The image installs qrencode for the panel's invite QR.

Use high-endurance A2 cards (Samsung PRO Endurance, SanDisk High Endurance).

### Building the image on GitHub
Actions > **Image** > Run workflow builds the Nano's image without the chain on a native ARM64 runner, boots it in QEMU and keeps it as a build artifact for 7 days. With *publish* ticked it also becomes the release `image-<version>`, after the same approval as an update.

- The base image is pinned in `boards/zero3.env` (`BASE_IMAGE`, `BASE_SHA256`). Armbian removes old community builds, so when the download fails, pin a newer one and test it on hardware.
- The Nano's bootloader is pinned separately (`UBOOT_DEB`, with checksums of the package and of the file): the U-Boot in Armbian's Nov 20 nightly does not start on a real Zero 3 (no LED, no kernel). The build writes a working build of the same U-Boot (DietPi's package) at 8 KiB, over the base image's. Board packages are held, so an update can't bring the old one back. When you pin a newer base image, boot it on a Zero 3 without this override first; drop `UBOOT_DEB` once Armbian's own works.
- `build/boot-test.sh` boots a copy of the image with a generic Ubuntu kernel. It checks the partitions growing, first boot, the services, the firewall, that SSH and mining are off and no account has a password, that the system's files belong to root and no console logs in by itself. Then it sets a password in the panel, changes settings and shuts down from the panel.
- It does **not** test the board's own bootloader, kernel, device tree or LEDs: QEMU has no Orange Pi. Boot every new base image on a real board before shipping it.

### Chain bootstrap
A node with no `chain.redb` runs `xkr-bootstrap` once, before xkrd starts. It fetches the chain from a web folder that holds `snapshot.json` and `chain.redb` (the `make-snapshot.sh` output, served by any web server):

- The source is the first line of `bootstrap.txt` on the card's XKRCONF partition (your own server), else `STATION/snapshot` on a factory test card, else `BOOTSTRAP_URL` in `/etc/xkr-node/bootstrap.conf`. Neither set: xkrd syncs from the network as before.
- The download resumes after a power cut or a dropped link. The panel's Node page shows progress, speed and time left.
- The chain goes in place only if its SHA-256 matches `snapshot.json` **and** `xkrd db verify-state` accepts it. That check compares the chain's state hashes with the list built into xkrd, so a server cannot hand out a chain of its own.
- Any failure removes the partial file and xkrd syncs from the network. The result is kept in `/var/lib/xkr-node/bootstrap-result.json`.
- `dev/bootstrap-test.sh` tests it on any Linux machine with a local server and a stand-in xkrd (CI runs it).

### Factory test (burn-in)
Put a file named `FACTORY_TEST` on a freshly written card's XKRCONF partition (`make_cards.py --factory-test http://<station>:8100` does it for every card it writes) and boot it in the rack. `xkr-firstboot` notices it and `xkr-factory-test` runs once the node is up. A typical file:
```
STATION=http://10.0.0.2:8100
BURN_MINUTES=60
```
Other keys, all optional: `SYNC_MINUTES=90`, `TEMP_MAX=85` (°C), `MIN_LINK=1000` (Mb/s), `MIN_WRITE_MBS=5`, `MIN_READ_MBS=15`, `CARD_MB=256`, `MEM_MB=0` (0 = a quarter of free memory), `REQUIRE_BOOTSTRAP=1`, `AFTER=stay|poweroff`, `KEEP=1` (no clean-up, for debugging).

| Check | Fails on |
|---|---|
| power | under-voltage or throttling (`vcgencmd`, Pi only), also after the load test |
| link | no link, slower than `MIN_LINK`, half duplex |
| download | the chain did not come from the station (`STATION/snapshot`), a bad checksum or a failed `verify-state` |
| card | 256 MiB written, read back from the card and compared: wrong data (bad or fake card) or too slow |
| memory | `memtester` |
| sync | not in sync with peers within `SYNC_MINUTES`, or a state hash mismatch |
| burn | every core at 100 % for `BURN_MINUTES`; the hottest sensor reaches `TEMP_MAX` |
| node after load | xkrd stopped answering or fell out of sync |

- **LEDs:** while it runs they cycle red, green, blue and white, one second each (on RGBW LEDs white is the separate white LED); check every LED by eye. At the end: solid green = passed and the station has the report; slow green blink = passed but the station did not answer; fast red blink = failed.
- **Report:** `/var/lib/xkr-node/factory-report.json`, `factory-report.json` on XKRCONF (read it on any computer), and a POST to `STATION/api/report`. It has the unit id, board serial, MAC, versions and every check with its value.
- **After a pass** the node forgets the test so the customer gets a real first start: settings, history, peers and node identity are removed, and so is the first-boot marker, so machine-id, SSH host keys and the TLS certificate are made new on the customer's first boot. `FACTORY_TEST` and `bootstrap.txt` are removed from XKRCONF and the journal is cleared. The synced chain stays. xkrd is stopped, so pulling the power is safe once the LEDs are green.
- **After a fail** nothing is cleaned up, but xkrd is stopped cleanly. To test again, pull the power and plug it back in: a running xkrd stopped that way would check its whole database on the next start, which takes about an hour on a Zero 3.
- While xkrd does not answer (starting, or checking its database after an unclean stop), the test keeps reporting what it is doing, and the station shows it ("node checking its database, 40 %").
- During the test the node sends its progress to the station (step, temperature, minutes left) about every 10 seconds.
- `dev/factory-test.sh` tests it on any Linux machine with a made-up `/sys`, a stand-in xkrd and station, and stand-ins for memtester, vcgencmd and systemctl (CI runs it).

### Test station
`producer/station.py` runs on any machine on the rack's network (Mac, Pi or Linux; Python standard library only):
```bash
python3 producer/station.py --snapshot snapshot/          # http://<this machine>:8100
python3 producer/make_cards.py --board zero3 --factory-test http://<this machine>:8100
```
- **Chain:** serves `snapshot/` (the `make-snapshot.sh` output) to the nodes, resumable. A gigabit port feeds 3 to 5 nodes at full card speed; more just take longer. Refresh it nightly into a new folder and swap a symlink while no rack is downloading.
- **Units page** (`/`): every unit as testing, passed, failed, silent (no word for 10 minutes) or shipped. It shows the step and temperature while testing, what failed, the hottest temperature, card and download speeds, and what is downloading now. `/unit/XKR-…` has every report, check by check.
- **Packing** (`/pack`): scan the QR code on the box card (a USB scanner types it in). Big green SHIP marks the unit shipped; red STOP for a failed, untested or retesting unit.
- **Quality page** (`/quality`): how many pass the first time, what fails, and every unit's temperatures and speeds side by side. A unit far from the others of its board (median and spread, from 9 units on) is marked unusual even if it passed. The packing page stops it until someone has looked and approved it, with a reason, on its page.
- **Parts and mix-ups:** each test also records the SD card's own serial number, maker and date. A unit whose board or card has since been tested as another unit is stopped; a card that moved to another board between two tests must be looked at. A card moved after the last test goes unnoticed: a unit that passed no longer talks to the station. `/quality` shows the SD cards by batch.
- **Old stock:** every 6 hours the station reads the published update manifest. A unit tested more than 30 days ago (`--shelf-days`) with older software is stopped at packing: test it again with a fresh image, or approve it.
- **Repair help:** a failed unit's page suggests fixes for each failed check. Press the one you tried; the next test shows whether it helped, and the fixes that usually work are shown with their score.
- **Box cards** (`/cards`): a card can only be printed after the unit passed, by the same rules as packing. Print four to an A4 sheet and cut from tick to tick: the dark then runs to the edge of the card (98 × 138 mm). On A6 stock that needs a printer with borderless printing. Needs `qrencode` and the company details under Settings. With `--factory-test`, `make_cards.py` doesn't open the card for printing.
- **Records:** every report and event (tested, approved, shipped, taken back, notes) goes into a log that can be added to but not edited. Each line holds the hash of the one before, so a change made behind the database's back shows on `/quality` and with `station.py --verify`. Someone who rewrites the whole chain could still hide it, so older backups are the proof.
- **Backups:** the live database is in `~/.xkr-station` (keep it out of synced folders). Within a minute of a change a checked copy goes to `production/station-backup/` (`--backup` for another place): one per day, the last 60 days plus the first of every month. To restore, stop the station and copy one to `~/.xkr-station/station.db`.
- **Only until it ships:** the station refuses and does not store anything from a shipped unit. A unit that comes back is taken back for testing on its page and must pass again. `/reports.csv` has every test with serial, MAC and numbers.
- `/FACTORY_TEST` hands out a ready file for copying onto a card by hand.
- The station trusts its network (anyone on it can post a report), so keep the rack on its own switch.
- `dev/station-test.sh` runs `xkr-bootstrap` through it (with a resumed download), posts good and bad reports, checks the pages (and that node text is escaped), the packing rules, the comparison between units, and that changed records and a restored backup are recognised. CI runs it.

## Running a Nano on a Mac
`dev/run-image.sh xkr-node-zero3-….img` starts an image as a virtual machine with the Nano's own kernel and 1 GB of memory (`brew install qemu e2fsprogs`). The panel is at https://localhost:8443 and memory use is logged every minute. It doesn't imitate the board's speed, SD card, Wi-Fi or LEDs.

## Developing the panel on a laptop
```bash
dev/run-dev.sh
```
Open http://127.0.0.1:8080 and choose a password. A mock node "catches up" from 2,000 blocks behind. Admin commands are only logged (`dev/state/admin.log`), and invites come from a sample xkrd log.

```bash
dev/api-test.sh http://127.0.0.1:8080
```
This runs the API checks: setup, login throttling, input checks, path traversal, logout and factory reset.

### The panel's UI (panel-ui/)
The panel is a Svelte 5 single-page app with shadcn-svelte components, taken from the xkr desktop app (kryptokrona/xkr, `feat/desktop-app`). Its look and themes (Hacker, I'm blue, Flashbang) come from the Aesir wallet. It is plain Vite, not SvelteKit, because the panel's CSP allows no inline scripts. It uses hash routes (`#/node`, `#/connect`, `#/settings`, `#/system`, `#/logs`); It needs Node 22 or newer.

```bash
cd panel-ui && npm ci
npm run dev        # http://localhost:5173/static/, /api proxied to XKR_PANEL_API (default http://127.0.0.1:8080, so start dev/run-dev.sh first)
npm run build      # writes rootfs/usr/local/lib/xkr-node/panel/static/ (replaces it)
```
The built files in `static/` are what the image ships, so build again after changing the UI. The image build doesn't need Node.

Licence: the components and theme come from the xkr repo, which is GPL-3.0, so the panel is GPL-3.0 as well. Units sold must come with an offer of the source.

## Not tested yet (needs real hardware or Linux)
- The factory test on several boards at once against one station. One Zero 3 has run the whole flow on a real card (bootstrap of the real 19 GB chain from the station, card test, memtester, sync, burn-in, report).
- The Nano's Wi-Fi. Its bootloader (the pinned DietPi U-Boot), kernel and device tree boot on a real Zero 3. The Pi 5 image hasn't been built yet.
- Zero 3 LEDs on a real ring. Checked on a bare board: `/dev/spidev1.0` appears, our `xkr-zero3-spi1` overlay muxes PH5–PH8 to SPI1 (Armbian's `spidev1_0` alone leaves the pins unclaimed), and led.py writes its frames at 3 MHz. The light itself, and the 74AHCT1G125 on the ring, still need a look.
- Pi 5 LEDs: Adafruit's NeoPixel driver on the RP1 PIO (GPIO10, header pin 19, the same wire as before). It needs `/dev/pio0`, which comes with current Pi 5 firmware and kernel. The driver is 1.0.0rc2, a release candidate. A 3.3 V data line into 5 V WS2812B usually works; a 74AHCT125 level shifter makes it certain.
- xkrd's `--private` invite log lines are parsed from `--log-json` output (`fields.invite`). Check against a real run, since there is no RPC for the invite yet.
- p2pool on a 1 GB Zero 3: measured only on the 4 GB board (peak 370 MB for the whole board with p2pool and a wallet resyncing). Without p2pool, Hugin relay rewards don't reach the payout address.
- Mining on a 1 GB board, and while the board is hot (the guard's freeze). Checked on a 4 GB Zero 3 (2026-12-06): `xkr-miner --pool` against xkrd's own p2pool gets its shares accepted (0 rejected, so the ARM64 hashes match), 84 H/s on 1 thread and 166 H/s on 2 at 64 °C on a bare board; `systemctl freeze`/`thaw` stops and resumes it; `IPAddressAllow=localhost` lets it reach 127.0.0.1:3333 and nothing else; it uses 1.5 MB (2.6 MB peak), so `MemoryHigh`/`MemoryMax` are now 8/16 MB.
- Updates on a real node (checked on the Zero 3: `xkr-update` runs and finds nothing new, unattended-upgrades allows only Debian's origins and holds Armbian's kernel and bootloader, needrestart is set to restart without asking):
  - a full `update-apply` with its systemd stop/start and rollback (on the Mac, only the check, signature, replay and auto-update decisions were tested, against local files)
  - a full node software update and its rollback (on the Mac: packing, signing, the manifest merge, the package check with good and bad packages, the panel's install flow against `dev/fake-admin.sh`)
  - unattended-upgrades installing a real Debian update, and needrestart then restarting services
  - the 04:30 reboot
