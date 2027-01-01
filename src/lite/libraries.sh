# SQLite, curl and OpenSSL, and the musl that everything is built with. /tools.sh reads this file. Whatever changes here
# has them built again, since the names of their folders are made from this text.

target=x86_64-linux-musl # as Debian and Clang call it
clang_needed=16          # the oldest that Blood takes
builders=6               # at once, since other things run on the machine too

# name, checksum, address. The last two are Debian's musl-dev 1.2.5-3.1~deb13u1 and linux-libc-dev 6.12.117-1, from where
# Debian keeps every file forever
sqlite_zip=c3408626159420e3096ff78825648787eb92e3e1250ecbae1ea096cfeb1fd782
sqlite_from=https://www.sqlite.org/2026/sqlite-amalgamation-3550000.zip
curl_tar=fc2186817a3966cc99567da5d7284bcd5ed0538d654a634f666ebeeeebe4b174
curl_from=https://github.com/curl/curl/releases/download/curl-8_24_0/curl-8.24.0.tar.xz
openssl_tar=809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
openssl_from=https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz
musl_deb=a3f7d47e452129bb65aae201d6c115abf4d5d3efb136b38b7c6b4fa03ec065e9
musl_from=https://snapshot.debian.org/file/f18c391f35feb8fc584b6ab741b13dbea6d73f1b
linux_deb=8b4848725a2705e5b1612f2135c44300716690ba762368ab87df127e9a5ed416
linux_from=https://snapshot.debian.org/file/70a24f2faafa6d008249156b7ec085e6a5740c49

sqlite_flags="-DSQLITE_ENABLE_FTS5 -DSQLITE_THREADSAFE=2 -DSQLITE_DQS=0 -DSQLITE_OMIT_LOAD_EXTENSION"
curl_flags="-DHAVE_CONFIG_H -DBUILDING_LIBCURL -DCURL_STATICLIB"
# TLS 1.2 and newer, the signatures and ciphers that it uses, and the program `openssl` for the tests. It reads no
# settings of the machine. Without the last word, Clang's assembler leaves the stack executable
openssl_options="linux-x86_64 --prefix=/usr --libdir=lib --openssldir=/etc/ssl no-autoload-config
  no-shared no-dso no-module no-tests no-docs no-async no-afalgeng no-engine no-legacy
  no-ssl3 no-tls1 no-tls1_1 no-dtls no-srp no-psk no-cmp no-ts no-ct no-quic
  no-idea no-seed no-rc2 no-rc4 no-rc5 no-bf no-cast no-camellia no-aria no-sm2
  no-sm3 no-sm4 no-mdc2 no-rmd160 no-whirlpool no-md4 no-gost no-siphash no-blake2
  no-ocb no-ec2m no-ssl-trace no-uplink no-sctp
  -O2 -Wa,--noexecstack"

# Each function has a shell of its own, so that no name of it is seen outside.

# undeb <package> <folder>: a .deb is an `ar` archive, with its files in data.tar
undeb() (
  name=$(ar t "$1" | grep '^data\.tar') || fail "$1 isn't a Debian package"
  mkdir -p "$2"
  case $name in
    *.xz) ar p "$1" "$name" | xz -dc | tar -x -f - -C "$2" ;;
    *) ar p "$1" "$name" | tar -x -f - -C "$2" ;;
  esac
)

# make_system <work> <to>: musl as Debian installs it, with the kernel's headers beside its own
make_system() (
  fetch "$musl_from" "$1/musl.deb" "$musl_deb"
  fetch "$linux_from" "$1/linux.deb" "$linux_deb"
  undeb "$1/musl.deb" "$2"
  undeb "$1/linux.deb" "$1/linux"
  headers=$2/usr/include/$target
  cp -RL "$1/linux/usr/include/linux" "$1/linux/usr/include/asm-generic" "$headers/"
  cp -RL "$1/linux/usr/include/x86_64-linux-gnu/asm" "$headers/asm"
)

# make_compiler <musl> <file>: compiles and links for musl with the machine's Clang, whose own C library it never sees
make_compiler() (
  version=$(clang --version | sed -n 's/.*clang version \([0-9]*\).*/\1/p' | head -n 1)
  [ "${version:-0}" -ge "$clang_needed" ] || fail "Blood needs Clang $clang_needed or newer, and \`clang\` is ${version:-something else}"
  own=$(clang -print-resource-dir)
  libraries=$1/usr/lib/$target
  cat >"$2" <<END
#!/bin/sh
for word; do case "\$word" in -c|-E|-S) links=no;; esac; done
[ -n "\$links" ] || set -- -static -nostdlib '$libraries/crt1.o' '$libraries/crti.o' "\$@" \\
  '-L$libraries' -lc '$libraries/crtn.o'
exec clang --target=$target -nostdinc -isystem '$own/include' -isystem '$1/usr/include/$target' "\$@"
END
  chmod 755 "$2"
)

# make_libraries <work> <to> <musl> <curl_config.h>: one archive with all of them, since the order of several can't be
# chosen in a Blood package
make_libraries() (
  echo "Building SQLite, curl and OpenSSL, once. It takes about a minute." >&2
  fetch "$sqlite_from" "$1/sqlite.zip" "$sqlite_zip" & one=$!
  fetch "$curl_from" "$1/curl.tar" "$curl_tar" & two=$!
  fetch "$openssl_from" "$1/openssl.tar" "$openssl_tar" & three=$!
  wait $one && wait $two && wait $three || fail "Not everything was downloaded"
  mkdir "$1/sqlite" "$1/curl" "$1/openssl" "$1/objects"
  # Perl can read a zip file and is needed for OpenSSL anyway. Not every machine has `unzip`
  perl -MIO::Uncompress::Unzip -e '
    my ($from, $to) = @ARGV;
    my $zip = IO::Uncompress::Unzip->new($from) or die "$from is no zip file\n";
    do {
      my ($name) = $zip->getHeaderInfo->{Name} =~ m{/(sqlite3\.[ch])$};
      if ($name) {
        open(my $file, ">", "$to/$name") or die "$to/$name: $!\n";
        while ($zip->read(my $part) > 0) { print $file $part }
        close $file or die "$to/$name: $!\n";
      }
    } while ($zip->nextStream == 1);' "$1/sqlite.zip" "$1/sqlite"
  tar -x -f "$1/curl.tar" -C "$1/curl"
  tar -x -f "$1/openssl.tar" -C "$1/openssl"
  sqlite=$1/sqlite curl=$(echo "$1"/curl/*) tls=$(echo "$1"/openssl/*) log=$1/log
  make_compiler "$3" "$1/cc"
  cp "$4" "$curl/lib/curl_config.h"

  # shellcheck disable=SC2086 # several words
  (cd "$tls" && CC=$1/cc AR=ar RANLIB=ranlib perl Configure $openssl_options && make -s -j$builders build_generated) \
    >"$log" 2>&1 || failed "$log"
  {
    printf 'all:'
    find "$curl/lib" -name '*.c' | sort | awk '{ n = split($0, p, "/"); sub(/\.c$/, "", p[n]); printf " %d-%s.o", NR, p[n] }'
    printf ' 0-sqlite3.o\n\n0-sqlite3.o:\n\t%s\n' "$1/cc -O2 $sqlite_flags -c $sqlite/sqlite3.c -o \$@"
    find "$curl/lib" -name '*.c' | sort | awk -v with="$1/cc -O2 $curl_flags -I$curl/include -I$curl/lib -I$tls/include" \
      '{ n = split($0, p, "/"); sub(/\.c$/, "", p[n]); printf "%d-%s.o:\n\t%s -c %s -o $@\n", NR, p[n], with, $0 }'
  } >"$1/objects/Makefile"
  make -s -j$((builders / 3)) -C "$1/objects" >"$log.objects" 2>&1 &
  objects=$!
  make -s -j$((builders - builders / 3)) -C "$tls" libssl.a libcrypto.a apps/openssl >"$log" 2>&1 || failed "$log"
  wait $objects || failed "$log.objects"

  cp "$tls/libssl.a" "$tls/libcrypto.a" "$1/objects/"
  (
    cd "$1/objects"
    {
      echo "CREATE libouter.a"
      for one in *.o; do echo "ADDMOD $one"; done
      printf 'ADDLIB libssl.a\nADDLIB libcrypto.a\nSAVE\nEND\n'
    } | ar -M
  ) >"$log" 2>&1 || failed "$log"
  mkdir "$2/include"
  cp "$1/objects/libouter.a" "$tls/apps/openssl" "$2/"
  cp -R "$tls/include/openssl" "$curl/include/curl" "$2/include/"
  rm -f "$2"/include/openssl/*.in "$2"/include/curl/Makefile*
  cp "$sqlite/sqlite3.h" "$2/include/"
)

failed() {
  tail -n 40 "$1" >&2
  fail "The C libraries couldn't be built"
}
