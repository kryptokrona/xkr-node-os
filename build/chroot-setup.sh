#!/bin/bash
# Runs inside the image (chroot) from build-image.sh: packages, users, services.
set -euo pipefail
BOARD=$1 KIND=$2
export DEBIAN_FRONTEND=noninteractive LC_ALL=C

# DNS for apt while in the chroot (the image's resolv.conf may point into /run)
if [[ -s /run/resolv.conf.build ]]; then
  mv /etc/resolv.conf /etc/resolv.conf.xkr-orig 2>/dev/null || true
  cp /run/resolv.conf.build /etc/resolv.conf
fi
# no service starts inside the chroot
printf '#!/bin/sh\nexit 101\n' > /usr/sbin/policy-rc.d; chmod 755 /usr/sbin/policy-rc.d

# A package that ships a config file we replaced (nftables.conf, ...) keeps ours without asking:
# now, and later on the node, where a question would stop the automatic updates.
cat > /etc/apt/apt.conf.d/51xkr-dpkg <<'A'
Dpkg::Options { "--force-confdef"; "--force-confold"; };
A
# The board vendor's kernel, bootloader, device tree and firmware stay at the base image's
# version, the one tested on hardware (Armbian's repository here is its beta one).
HOLD=$(dpkg-query -W -f '${db:Status-Abbrev} ${Package}\n' | awk '$1=="ii" && $2 ~ /^(linux-(image|dtb|u-boot|headers)-|armbian-|raspi-firmware|rpi-eeprom|raspberrypi-(kernel|bootloader))/ {print $2}')
echo "held at the base image's version:" $HOLD
# shellcheck disable=SC2086
[[ -z "$HOLD" ]] || apt-mark hold $HOLD

apt-get update
apt-get -y upgrade
apt-get install -y --no-install-recommends \
  python3 sudo openssl curl ca-certificates iproute2 \
  avahi-daemon libnss-mdns nftables qrencode \
  cloud-guest-utils e2fsprogs dosfstools \
  openssh-server unattended-upgrades needrestart memtester

# ---------------------------------------------------------------- users
id xkr        >/dev/null 2>&1 || useradd --system --home-dir /var/lib/xkr --no-create-home --shell /usr/sbin/nologin xkr
id xkr-panel  >/dev/null 2>&1 || useradd --system --home-dir /var/lib/xkr-node --no-create-home --shell /usr/sbin/nologin xkr-panel
id xkr-led    >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin xkr-led
id xkr-miner  >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin xkr-miner
usermod -aG xkr-panel xkr-led
# Owner's SSH account: key-only, no password, sudo. Off until a key is added in the panel.
id xkr-admin  >/dev/null 2>&1 || useradd --create-home --shell /bin/bash xkr-admin
usermod -aG systemd-journal xkr-admin
passwd -l xkr-admin >/dev/null
echo "xkr-admin ALL=(ALL) NOPASSWD: ALL" > /etc/sudoers.d/xkr-admin; chmod 440 /etc/sudoers.d/xkr-admin
chmod 440 /etc/sudoers.d/*          # Armbian ships one of its own with loose permissions
visudo -c
chown -R root:root /boot                # Armbian leaves its build user on boot.cmd

# Default users of the base images: none may keep a password.
for u in pi orangepi armbian; do id "$u" >/dev/null 2>&1 && userdel -r "$u" 2>/dev/null || true; done
passwd -l root >/dev/null

# ---------------------------------------------------------------- LED driver
# The Pi 5 drives the strip with Adafruit's NeoPixel driver on the RP1 PIO. It goes in its own
# venv, pinned by hash, prebuilt wheels only. The Zero 3 (Nano) keeps the stdlib SPI driver: nothing to install.
LED_DRIVER=$(sed -n 's/^XKR_LED_DRIVER=//p' /etc/xkr-node/board.env)
if [[ "$LED_DRIVER" == pi5-pio ]]; then
  apt-get install -y --no-install-recommends python3-venv
  python3 -m venv /opt/xkr-led
  /opt/xkr-led/bin/pip install --no-cache-dir --require-hashes --only-binary :all: -r /tmp/pi5-led-requirements.txt
  /opt/xkr-led/bin/python -c "import adafruit_raspberry_pi5_neopixel_write"
  install -d /etc/systemd/system/xkr-led.service.d
  cat > /etc/systemd/system/xkr-led.service.d/pi5-pio.conf <<'D'
[Service]
ExecStart=
ExecStart=/opt/xkr-led/bin/python -I /usr/local/lib/xkr-node/led.py
ExecStopPost=
ExecStopPost=/opt/xkr-led/bin/python -I /usr/local/lib/xkr-node/led.py --off
DeviceAllow=/dev/pio0 rw
D
fi

# ---------------------------------------------------------------- services
systemctl enable xkr-firstboot.service xkrd.service xkr-panel.service xkr-led.service xkr-update.timer xkr-health.timer \
  xkr-factory-test.service   # starts only on a card with FACTORY_TEST on XKRCONF
# xkr-miner.service and xkr-miner-guard.timer stay off: the owner turns mining on in the panel
# (xkr-admin apply-mining).
systemctl enable nftables.service avahi-daemon.service unattended-upgrades.service
systemctl disable ssh.service ssh.socket 2>/dev/null || true
case "$KIND" in
  raspios)
    systemctl disable userconfig.service rpi-resize.service 2>/dev/null || true
    mkdir -p /etc/cloud && touch /etc/cloud/cloud-init.disabled     # trixie images use cloud-init
    ;;
  armbian)
    systemctl disable armbian-resize-filesystem.service 2>/dev/null || true
    rm -f /root/.not_logged_in_yet
    # Armbian logs root in by itself on the screen and serial port until its wizard has run
    rm -rfv /etc/systemd/system/getty@.service.d /etc/systemd/system/serial-getty@.service.d
    if grep -rqs autologin /etc/systemd/system; then echo "a console still logs in by itself" >&2; exit 1; fi
    ;;
esac

# ---------------------------------------------------------------- SD-card care
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/xkr-node.conf <<'J'
[Journal]
Storage=persistent
SystemMaxUse=64M
SyncIntervalSec=5min
J
# The OS keeps itself up to date: every day, Debian's security fixes, stable updates and point
# releases install on their own (apt-daily-upgrade.timer, around 06:00).
# Not automatic: the board vendor's packages (Armbian / Raspberry Pi: kernel, device tree,
# bootloader). A bad one can leave a node that no longer boots, so those ship in a tested image.
# Services that use an updated library are restarted right away (needrestart). If a package asks
# for a reboot, the node reboots at 04:30 (about a minute offline); the panel shows it pending.
cat > /etc/apt/apt.conf.d/52xkr-node <<'A'
Unattended-Upgrade::Origins-Pattern {
  "origin=Debian,codename=${distro_codename},label=Debian";
  "origin=Debian,codename=${distro_codename}-updates";
  "origin=Debian,codename=${distro_codename}-security,label=Debian-Security";
};
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
Unattended-Upgrade::MinimalSteps "true";
Unattended-Upgrade::AutoFixInterruptedDpkg "true";
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
A
mkdir -p /etc/needrestart/conf.d
cat > /etc/needrestart/conf.d/xkr-node.conf <<'N'
$nrconf{restart} = 'a';          # restart affected services without asking
$nrconf{kernelhints} = 0;        # the kernel is updated with the image, not by apt
N
# mDNS: <hostname>.local (xkr-firstboot names the node after its unit id, e.g. xkr-pya3vn)
sed -i 's/^#\?publish-workstation=.*/publish-workstation=no/' /etc/avahi/avahi-daemon.conf

install -d -m 750 -o xkr-panel -g xkr-panel /var/lib/xkr-node
apt-get clean
rm -rf /var/lib/apt/lists/* /var/cache/apt/*.bin /etc/ssh/ssh_host_* /var/log/*.log
truncate -s 0 /etc/machine-id
rm -f /usr/sbin/policy-rc.d
if [[ -e /etc/resolv.conf.xkr-orig || -L /etc/resolv.conf.xkr-orig ]]; then mv -f /etc/resolv.conf.xkr-orig /etc/resolv.conf; fi
echo "chroot setup done ($BOARD, $KIND)"
