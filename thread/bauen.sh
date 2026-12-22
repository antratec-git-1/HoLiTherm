#!/bin/bash
# Baut das Programm des Thread-Routers, das HoLiTherm mitbringt (otbr-agent-arm64.xz): OpenThread Border Router.
#
# Auf dem Raspberry Pi ist dafür nichts zu tun, HoLiTherm packt die fertige Datei aus. Dieses Skript zeigt, woraus sie
# entstanden ist, und jeder kann sie damit nachbauen: Mit denselben Paketen kommt genau dieselbe Datei heraus.
#
# Es läuft in einem Debian 12 für 64-Bit-ARM, zum Beispiel in einer virtuellen Maschine oder einem Container, mit den
# Paketen
#   build-essential ninja-build cmake pkg-config libnftnl-dev libmnl-dev ca-certificates curl xz-utils
# (gebaut mit gcc 12.2.0-14+deb12u1, libnftnl 1.2.4-2, libmnl 1.0.4-3). Ein dort gebautes Programm läuft auch auf
# Debian 13 und dem jeweiligen Raspberry Pi OS. libnftnl steckt fest darin; vom System braucht es nur, was dort immer
# da ist (libc, libstdc++, libgcc, libmnl).
#
# Aufruf:  bash thread/bauen.sh <Ordner für die fertige Datei> [Ordner zum Bauen]
set -euo pipefail
VERSION=2026.11.0
QUELLE=https://github.com/openthread/ot-br-posix/releases/download/v$VERSION/ot-br-posix-v$VERSION.tar.gz
SHA256=a96093f0cc970b03268ef2a7bb188eae36ac63305de806c9e9ad7f734761880c
export SOURCE_DATE_EPOCH=1793493148   # 1. November 2026, die Freigabe dieser Version – statt der Uhrzeit des Bauens
export LC_ALL=C TZ=UTC

ZIEL=$(realpath "${1:?Bitte den Ordner für die fertige Datei angeben}")
BAU=$(realpath -m "${2:-/var/tmp/holitherm-thread-bau}")
HIER=$(realpath "$(dirname "$0")")
LIB=/usr/lib/$(gcc -print-multiarch)
[ "$(dpkg --print-architecture)" = arm64 ] || { echo "Bitte auf einem 64-Bit-ARM-System bauen."; exit 1; }

rm -rf "$BAU/quelle" "$BAU/fertig"
mkdir -p "$BAU/quelle"
[ -f "$BAU/quelle.tar.gz" ] || curl -fsSL -o "$BAU/quelle.tar.gz" "$QUELLE"
echo "$SHA256  $BAU/quelle.tar.gz" | sha256sum --check --quiet
tar xzf "$BAU/quelle.tar.gz" -C "$BAU/quelle" --strip-components=1

# Ohne Pfade des Baurechners, mit den üblichen Schutzmaßnahmen. array-bounds: ein Fehlalarm von GCC in Mbed TLS.
FLAGS="-ffile-prefix-map=$BAU/quelle=. -ffile-prefix-map=$BAU/fertig=. -ffile-prefix-map=$HIER=."
FLAGS="$FLAGS -fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=2"
cmake -GNinja -S "$BAU/quelle" -B "$BAU/fertig" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_POSITION_INDEPENDENT_CODE=ON \
  -DCMAKE_C_FLAGS="$FLAGS -Wno-error=array-bounds" -DCMAKE_CXX_FLAGS="$FLAGS" \
  -DCMAKE_EXE_LINKER_FLAGS="-pie -Wl,-z,relro,-z,now" \
  -Dpkgcfg_lib_LIBNFTNL_nftnl="$LIB/libnftnl.a" \
  -DBUILD_TESTING=OFF -DOTBR_VERSION=$VERSION -DOT_PACKAGE_VERSION=$VERSION \
  -DOTBR_VENDOR_NAME=HoLiTherm -DOTBR_PRODUCT_NAME=Thread-Router \
  -DOTBR_REST=ON -DOTBR_WEB=OFF -DOTBR_DBUS=OFF -DOTBR_MDNS=openthread -DOTBR_NFTABLES=ON \
  -DOTBR_BORDER_ROUTING=ON -DOTBR_BACKBONE_ROUTER=ON -DOTBR_SRP_SERVER_AUTO_ENABLE=ON \
  -DOTBR_TREL=OFF -DOTBR_NAT64=OFF -DOTBR_DNS_UPSTREAM_QUERY=OFF \
  -DOT_THREAD_VERSION=1.4 -DOT_POSIX_RCP_HDLC_BUS=ON -DOT_RCP_RESTORATION_MAX_COUNT=2 \
  -DOT_POSIX_FACTORY_CONFIG=/etc/holitherm/openthread.conf -DOT_POSIX_PRODUCT_CONFIG=/etc/holitherm/openthread.conf \
  -DOT_PROJECT_CONFIG="$HIER/openthread-holitherm-config.h" > "$BAU/cmake.log" 2>&1 \
  || { tail -30 "$BAU/cmake.log"; exit 1; }
ninja -C "$BAU/fertig" otbr-agent > "$BAU/ninja.log" 2>&1 || { tail -30 "$BAU/ninja.log"; exit 1; }

PROGRAMM="$BAU/otbr-agent"
cp "$BAU/fertig/src/agent/otbr-agent" "$PROGRAMM"
strip --strip-all "$PROGRAMM"
xz -9e --stdout "$PROGRAMM" > "$ZIEL/otbr-agent-arm64.xz"
echo "OpenThread Border Router $VERSION"
echo "Programm: $(stat -c %s "$PROGRAMM") Bytes, SHA-256 $(sha256sum "$PROGRAMM" | cut -d' ' -f1)"
echo "Gepackt:  $(stat -c %s "$ZIEL/otbr-agent-arm64.xz") Bytes"
readelf -d "$PROGRAMM" | grep NEEDED
