#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG_NAME="antigravity-quota-tracker"
ARCH="all"

if [[ $# -ge 1 && -n "${1:-}" ]]; then
    VERSION="${1#v}"
else
    VERSION="$(python3 -c '
import pathlib, re
text = pathlib.Path("'"${ROOT_DIR}"'/agy_quota/__init__.py").read_text(encoding="utf-8")
m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", text)
print(m.group(1) if m else "1.0.0")
')"
fi

BUILD_ROOT="${ROOT_DIR}/build/deb/${PKG_NAME}_${VERSION}_${ARCH}"
DIST_DIR="${ROOT_DIR}/dist"
SHARE_APP_DIR="${BUILD_ROOT}/usr/share/${PKG_NAME}"

rm -rf "${BUILD_ROOT}"
mkdir -p \
    "${BUILD_ROOT}/DEBIAN" \
    "${BUILD_ROOT}/usr/bin" \
    "${BUILD_ROOT}/usr/lib/systemd/user" \
    "${BUILD_ROOT}/usr/share/applications" \
    "${BUILD_ROOT}/usr/share/doc/${PKG_NAME}" \
    "${SHARE_APP_DIR}/agy_quota" \
    "${SHARE_APP_DIR}/bin" \
    "${SHARE_APP_DIR}/systemd" \
    "${DIST_DIR}"

# Copy Python package & entrypoints
install -m 0644 "${ROOT_DIR}"/agy_quota/*.py "${SHARE_APP_DIR}/agy_quota/"
chmod 0755 "${SHARE_APP_DIR}/agy_quota/browser_helper.py"

install -m 0755 "${ROOT_DIR}/bin/agy-quota-daemon" "${SHARE_APP_DIR}/bin/agy-quota-daemon"
install -m 0755 "${ROOT_DIR}/bin/agy-quota-ctl" "${SHARE_APP_DIR}/bin/agy-quota-ctl"
install -m 0755 "${ROOT_DIR}/bin/agy-quota-genmon" "${SHARE_APP_DIR}/bin/agy-quota-genmon"
install -m 0755 "${ROOT_DIR}/install.py" "${SHARE_APP_DIR}/install.py"
install -m 0644 "${ROOT_DIR}/systemd/agy-quota.service" "${SHARE_APP_DIR}/systemd/agy-quota.service"
install -m 0644 "${ROOT_DIR}/systemd/agy-quota.service" "${BUILD_ROOT}/usr/lib/systemd/user/agy-quota.service"

# Documentation & MIT license
install -m 0644 "${ROOT_DIR}/LICENSE" "${BUILD_ROOT}/usr/share/doc/${PKG_NAME}/copyright"
install -m 0644 "${ROOT_DIR}/README.md" "${BUILD_ROOT}/usr/share/doc/${PKG_NAME}/README.md"

# /usr/bin CLI wrappers
cat > "${BUILD_ROOT}/usr/bin/agy-quota-daemon" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/antigravity-quota-tracker/bin/agy-quota-daemon "$@"
EOF

cat > "${BUILD_ROOT}/usr/bin/agy-quota-ctl" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/antigravity-quota-tracker/bin/agy-quota-ctl "$@"
EOF

cat > "${BUILD_ROOT}/usr/bin/agy-quota-genmon" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/antigravity-quota-tracker/bin/agy-quota-genmon "$@"
EOF

cat > "${BUILD_ROOT}/usr/bin/agy-quota-setup" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/share/antigravity-quota-tracker/install.py "$@"
EOF

chmod 0755 \
    "${BUILD_ROOT}/usr/bin/agy-quota-daemon" \
    "${BUILD_ROOT}/usr/bin/agy-quota-ctl" \
    "${BUILD_ROOT}/usr/bin/agy-quota-genmon" \
    "${BUILD_ROOT}/usr/bin/agy-quota-setup"

# Desktop launcher entry
cat > "${BUILD_ROOT}/usr/share/applications/${PKG_NAME}.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Antigravity Quota Tracker
Comment=Monitor Antigravity Gemini 5-Hour & Weekly quota on Linux
Exec=/usr/bin/agy-quota-ctl toggle-popup
Icon=utilities-system-monitor
Terminal=false
Categories=Utility;Monitor;GTK;
StartupNotify=false
EOF
chmod 0644 "${BUILD_ROOT}/usr/share/applications/${PKG_NAME}.desktop"

INSTALLED_SIZE="$(du -sk "${BUILD_ROOT}/usr" | awk '{print $1}')"

cat > "${BUILD_ROOT}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_SIZE}
Maintainer: Brooky <hanifsetyananda17@gmail.com>
Homepage: https://github.com/hanifsetyananda/antigravity-quota-tracker
Depends: python3 (>= 3.9), python3-gi, python3-gi-cairo, python3-cairo, gir1.2-gtk-3.0, gir1.2-pango-1.0
Recommends: xfce4-panel, xfce4-genmon-plugin, libnotify-bin, xclip | xsel
Description: Native Linux GTK3 & XFCE4 navbar quota tracker for Antigravity Gemini
 Lightweight native Linux background daemon, XFCE4 panel circular progress
 indicator (Genmon + PyCairo), and GTK3 popup for tracking Google Antigravity
 Gemini 5-Hour and Weekly usage quotas with multi-account OAuth switching.
EOF
chmod 0644 "${BUILD_ROOT}/DEBIAN/control"

cat > "${BUILD_ROOT}/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    echo "================================================================"
    echo " Antigravity Quota Tracker berhasil dipasang!"
    echo " Jalankan perintah berikut sebagai user desktop Anda (tanpa sudo)"
    echo " untuk mendaftarkan indikator navbar XFCE4 & layanan autostart:"
    echo ""
    echo "   agy-quota-setup"
    echo "================================================================"
fi
exit 0
EOF
chmod 0755 "${BUILD_ROOT}/DEBIAN/postinst"

OUT_DEB="${DIST_DIR}/${PKG_NAME}_${VERSION}_${ARCH}.deb"
dpkg-deb --build --root-owner-group "${BUILD_ROOT}" "${OUT_DEB}"

(
    cd "${DIST_DIR}"
    sha256sum "$(basename "${OUT_DEB}")" > "$(basename "${OUT_DEB}").sha256"
)

echo "Built Debian package: ${OUT_DEB}"
