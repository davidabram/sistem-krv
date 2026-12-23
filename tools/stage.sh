#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
rm -rf pkg blood-ibex/lib
mkdir -p pkg blood-ibex/lib
for name in http jsonrpc schedule tls toml verify; do
  cp -R --no-preserve=mode "$1/pkg/$name" "pkg/$name"
done
cp --no-preserve=mode "$2/libsistem_native.a" blood-ibex/lib/
