<p align="center">
  <img src="docs/images/logo.svg" alt="Kryptokrona" width="160">
</p>

<h1 align="center">XKR Node OS</h1>

<p align="center">
  <b>Your own Kryptokrona node. Plug it in, open the panel, done.</b><br>
  The operating system behind the XKR Node Nano and Mini: in sync within minutes, run from a clean web panel, and kept up to date with signed updates.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: GPL-3.0" src="https://img.shields.io/badge/license-GPL--3.0-blue"></a>
  <img alt="Debian 13" src="https://img.shields.io/badge/Debian-13%20trixie-a80030">
  <img alt="arm64" src="https://img.shields.io/badge/arch-arm64-555">
  <img alt="Updates: Ed25519 signed" src="https://img.shields.io/badge/updates-Ed25519%20signed-2ea44f">
</p>

<p align="center">
  <img src="docs/images/node.png" alt="The XKR Node panel: node status, what the node does, and graphs of the last 24 hours" width="900">
</p>

---

## Why run a node?

Every node makes Kryptokrona stronger: more places to sync from, more relays for private Hugin messages, and fewer reasons to trust anyone else's server. XKR Node OS makes running one something anyone can do, with no terminal, no config files and no week-long sync.

## Ready in minutes

1. **Plug in** Ethernet and power.
2. **Scan the QR code** on the card in the box. The panel opens on your phone or laptop.
3. **Choose a password** and answer a few plain questions.

That's it. The card already holds the whole Kryptokrona chain, so the node catches up in minutes instead of days.

<p align="center">
  <img src="docs/images/welcome.png" alt="The first screen: choose a password" width="700">
</p>

## What's inside

|   |   |
|---|---|
| **A panel you'll actually like** | A fast, clean web panel with live sync status, the time since the last block, connections, temperature, memory and storage. Graphs show the last 24 hours. Light and dark mode. |
| **Public or private, your call** | Run a public node that helps the whole network, or a private one only you use. A private node gives you a wallet invite as a QR code: scan it and your wallet talks to your own node. |
| **Hugin relay** | Relay Kryptokrona's private Hugin messages for everyone, and earn relay rewards to your own address. |
| **p2pool built in** | Your node can run its own p2pool for miners on your network or the internet. |
| **Mining with spare power** | Opt in and the node mines into its own p2pool. It pauses by itself while syncing or running hot, and never gets in the way of the node. |
| **Status light** | An LED strip shows at a glance whether the node is syncing, healthy or needs you. Pick its colour and brightness. |
| **Hands-off updates** | Debian security fixes install by themselves. New xkrd releases and new node software (panel, services) arrive as signed updates, with one click or overnight. |
| **Rolls back by itself** | If an update doesn't come up cleanly, the node goes back to the version that worked. |

<table>
  <tr>
    <td><img src="docs/images/settings.png" alt="Settings: public or private node, Hugin relay, p2pool, mining and the light"></td>
    <td><img src="docs/images/system.png" alt="System: signed xkr and node software updates, power, password and SSH"></td>
  </tr>
  <tr>
    <td align="center"><sub>Settings: public or private, Hugin, p2pool, mining, the light</sub></td>
    <td align="center"><sub>System: one-click signed updates, power, password, SSH</sub></td>
  </tr>
</table>

## Secure by design

- **No default passwords.** You set the password the first time you open the panel.
- **Your network only.** The panel and SSH answer only on your local network, even if a port is forwarded by mistake.
- **Locked down.** Every system account is locked, SSH is off (and key-only when you turn it on), and the node software runs as unprivileged users under strict sandboxing.
- **Nothing shared between units.** Certificates, keys and node identity are created on each node's first boot.
- **Signed updates only.** Every update is checked against an Ed25519 signature and a SHA-256 checksum, and an old update can't be replayed to downgrade a node.
- Built with the UK PSTI, EU RED / EN 18031 and California SB-327 requirements in mind.

## The hardware

| | **XKR Node Nano** | **XKR Node Mini** |
|---|---|---|
| Board | Orange Pi Zero 3 | Raspberry Pi 5 |
| Best for | A quiet, low-power node at home | Node, Hugin relay and p2pool, all at once |
| Storage | 64 GB microSD with the chain preloaded | 64 GB microSD with the chain preloaded |

Forgot your password? Put an empty file named `RESET` on the card's small `XKRCONF` drive and boot again. Your settings are cleared, the blockchain stays.

## Already running a node?

If you run Kryptokrona by hand on Debian 13 (arm64), such as on a Raspberry Pi 4, XKR Node OS can take it over without syncing again. Your accounts and SSH stay as they are. See [Installing on a machine that already runs Debian](DEVELOPER.md#installing-on-a-machine-that-already-runs-debian).

## For developers

Building images, the panel, signed releases and how everything fits together: **[DEVELOPER.md](DEVELOPER.md)**.

## License

GPL-3.0. See [LICENSE](LICENSE). The node runs [xkrd](https://github.com/kryptokrona/xkr), the Kryptokrona daemon.
