#!/bin/bash
# NijiOS branding installer. Run as root from the repo's branding/ folder:
#   cd ~/nijios/branding && bash install-branding.sh
# Safe to run again: every step checks whether it was already done.
set -e
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }

echo "== 1. prompt + fastfetch-on-login (/etc/profile)"
if ! grep -q ">>> NijiOS prompt >>>" /etc/profile; then
  cp -v /etc/profile /etc/profile.bak-nijios
  { echo; cat profile-nijios.sh; } >> /etc/profile
else echo "already there"; fi

echo "== 2. fastfetch logo + config"
install -vDm644 logo.txt /usr/share/nijios/logo.txt
install -vDm644 fastfetch-config.jsonc /etc/skel/.config/fastfetch/config.jsonc
install -vDm644 fastfetch-config.jsonc /root/.config/fastfetch/config.jsonc
# /etc/skel only applies to new users, so update coder too if it already exists
if id coder >/dev/null 2>&1; then
  install -d -o coder -g coder /home/coder/.config /home/coder/.config/fastfetch
  install -vm644 -o coder -g coder fastfetch-config.jsonc /home/coder/.config/fastfetch/config.jsonc
fi

echo "== 3. login banner + message of the day"
[ -f /etc/issue.bak-nijios ] || { [ -f /etc/issue ] && cp -v /etc/issue /etc/issue.bak-nijios || true; }
install -vm644 issue /etc/issue
install -vm644 motd /etc/motd

echo "== 4. GRUB menu colors"
if ! grep -q "menu_color_highlight" /boot/grub/grub.cfg; then
  cp -v /boot/grub/grub.cfg /boot/grub/grub.cfg.bak-nijios
  sed -i '/^set timeout=/a set menu_color_normal=light-gray/black\nset menu_color_highlight=black/light-cyan\nset color_normal=light-gray/black' /boot/grub/grub.cfg
  grub-script-check /boot/grub/grub.cfg && echo "grub.cfg OK"
else echo "already there"; fi

echo "== 5. tmux + vim"
install -vm644 tmux.conf /etc/tmux.conf
if ! grep -q ">>> NijiOS competitive" /etc/vimrc 2>/dev/null; then
  { echo; cat vimrc-nijios.vim; } >> /etc/vimrc
else echo "already there"; fi

echo "== 6. normal user 'coder'"
if ! id coder >/dev/null 2>&1; then
  useradd -m -s /bin/bash coder
  echo gray > /home/coder/.niji-rank
  chown coder:coder /home/coder/.niji-rank
  echo "created coder -> now run: passwd coder"
else echo "coder already exists"; fi
[ -f /root/.niji-rank ] || echo gray > /root/.niji-rank

echo "done. Log out and back in to see the prompt; reboot to see the GRUB colors."

