#!/bin/sh
# The tools of this repository: tests, gates, reviews, pictures. `./tools.sh help` lists them.
#
# This script fetches Blood by its checksum and builds the C libraries, once, then the program in src/tools, whenever its
# files have changed, and starts it. Everything is kept in .cache/blood/. It needs `clang` 16 or newer, `curl`, `tar`,
# `xz`, `ar`, `make`, `perl` and `flock`.
set -eu
umask 022 # some machines have another one, and the tests compare what files may be

root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
cache=$root/.cache/blood
export LC_ALL=C.UTF-8 NIX_CC_WRAPPER_SUPPRESS_TARGET_WARNING=1

blood_tar=48d8559540831112ae35d5699db990eec5176566eee8e3ac29505fd34e62c1e6
blood_from=https://github.com/anomalyco/blood/releases/download/v0.0.26/blood-0.0.26-linux-x86_64.tar.gz

# The gates and the tests run on a network of their own, which has nothing but this machine. So they can't download anything
by_itself=
case ${1:-} in
  gate | tests) [ -n "${SWARM_OFFLINE:-}" ] || { export SWARM_OFFLINE=1; by_itself=1; } ;;
esac

fail() {
  echo "$*" >&2
  exit 1
}

for program in clang curl tar xz ar make perl flock sha256sum; do
  command -v "$program" >/dev/null || fail "\`$program\` isn't installed. Building the C libraries needs it"
done

# fetch <address> <file> <checksum>: tries again after 2 and 10 seconds, because a server can be away for a moment
fetch() {
  [ -z "${SWARM_OFFLINE:-}" ] || fail "$1 isn't here yet. Run: just prepare"
  for pause in 2 10 0; do
    code=$(curl --fail --location --silent --show-error --connect-timeout 30 --speed-limit 1 --speed-time 30 \
      --output "$2" --write-out '%{http_code}' "$1") && break
    # what it refuses, it would refuse again
    case $code in 4??) pause=0 ;; esac
    [ "$pause" -gt 0 ] || fail "$1 couldn't be downloaded"
    sleep "$pause"
  done
  found=$(sha256sum "$2" | cut -d ' ' -f 1)
  [ "$found" = "$3" ] && return
  rm -f "$2"
  fail "$1 has the checksum $found, not $3. Nothing was started"
}

hash_of() { sha256sum | cut -c 1-16; }

# made <folder> <function> <words…>: the folder that this function fills. What fails leaves nothing behind
made() {
  [ -d "$1" ] && return
  work=$(mktemp -d "$1.XXXXXX")
  mkdir "$work/new"
  to=$1 make=$2
  shift 2
  "$make" "$work" "$work/new" "$@"
  mv "$work/new" "$to"
  rm -rf "${work:?}"
  work=
}

make_blood() {
  fetch "$blood_from" "$1/blood.tar.gz" "$blood_tar"
  tar -x -z -f "$1/blood.tar.gz" -C "$2"
}

# says every 15 seconds that it goes on, since a gate ends whatever is silent for a minute. Until it's told to stop, or
# this script is gone
tells() {
  trap 'kill "$pause"; exit' TERM
  while :; do
    sleep 15 &
    pause=$!
    wait "$pause"
    kill -0 $$ 2>/dev/null || exit 0
    echo "… still getting the tools ready" >&2
  done
}

# However this script ends, nothing of it is left. `tells` holds what it says open, so whoever reads that to its end would
# wait for it
work=
teller=
ends() {
  [ -z "$work" ] || rm -rf "${work:?}"
  [ -z "$teller" ] || kill "$teller" 2>/dev/null || :
}
trap ends EXIT

. "$root/src/lite/libraries.sh"

mkdir -p "$cache/home"
recipe=$(cat "$root/src/lite/libraries.sh" "$root/src/lite/curl_config.h" | hash_of)
musl=$cache/musl-$recipe
libraries=$cache/libraries-$recipe
[ -d "$libraries" ] || { tells & teller=$!; } # only the first time takes long
exec 9>"$cache/lock" # several parts of a gate start at the same time: the first one builds, and the others wait
flock 9
blood=$cache/blood-$(printf '["%s"]' "$blood_tar" | hash_of)
made "$blood" make_blood
made "$musl" make_system
made "$libraries" make_libraries "$musl" "$root/src/lite/curl_config.h"
vendor=$root/src/lite/vendor # Blood reads no links, and nothing outside a package
if [ "$(cat "$vendor/from" 2>/dev/null)" != "${libraries##*/}" ]; then
  rm -rf "$vendor"
  mkdir "$vendor"
  cp -R "$libraries/libouter.a" "$libraries/include" "$vendor/"
  printf %s "${libraries##*/}" >"$vendor/from"
fi

# Built in a workspace of its own: in src/ it couldn't be while the product doesn't compile
export TOOLS_ROOT="$root" TOOLS_BLOOD="$blood/blood" TOOLS_MUSL="$musl" TOOLS_LIBRARIES="$libraries"
parts="lite machines sys tools"
now=$(cd "$root/src" && find $parts workspace.blood -type f ! -path 'lite/vendor/*' | sort | xargs sha256sum | hash_of)-$recipe
if [ "$(cat "$cache/tools.from" 2>/dev/null)" != "$now" ] || [ ! -x "$cache/tools" ]; then
  alone=$cache/tools-alone
  rm -rf "$alone"
  mkdir "$alone"
  for part in $parts; do cp -R "$root/src/$part" "$alone/"; done
  cp "$root/src/package.lock" "$alone/"
  toolchain=$(grep -o 'toolchain: "[^"]*"' "$root/src/workspace.blood")
  echo "Workspace { members: [\"lite\", \"machines\", \"sys\", \"tools\", \"tools/main\"], $toolchain }" >"$alone/workspace.blood"
  (
    cd "$alone"
    env HOME="$cache/home" XDG_CACHE_HOME="$cache/home/.cache" BLOOD_NATIVE_TARGET=x86_64-unknown-linux-musl \
      BLOOD_MUSL_SYSROOT="$musl" BLOOD_DEV_BACKEND=x64 \
      "$blood/blood" build tools.main.main --dev --slot tools -o "$cache/tools.new" >"$cache/tools.log" 2>&1
  ) || { cat "$cache/tools.log" >&2; fail "src/tools couldn't be built"; }
  mv "$cache/tools.new" "$cache/tools" # another one may be running the old one
  printf %s "$now" >"$cache/tools.from"
fi
exec 9>&-
ends # the program takes the place of this script, which so never gets to its end
[ -z "$by_itself" ] || exec perl "$root/src/tools/alone.pl" "$cache/tools" "$@"
exec "$cache/tools" "$@"
