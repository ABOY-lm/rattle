#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# test.sh [CRATE...]: builds each crate of stack/ with rustc alone, in the
# order of CRATES below, and runs its tests. With no names, every crate.
# A crate with src/main.rs is also built as a program, $STACK_OUT/NAME.
# No Cargo and no crates.io: the code is Rattle's Rust dialect, and each
# crate may use only the crates listed before it.
#
# With names, only they and the crates they use are built (the full run
# checks the others).
#
# controls.py tests one planted change at a time, and uses three variables to
# rebuild only what the change can reach:
#   STACK_BUILD_ONLY=1   build every library and run no tests (the clean build)
#   STACK_REUSE=DIR      take a library from DIR, a clean build, unless its
#                        folder is STACK_DIRTY or it depends on a rebuilt one
#   STACK_DIRTY=FOLDER   the folder that holds the change
# A crate named on the command line must be rebuilt: when the change can't
# reach it, the run fails instead of testing the clean code.
#
# Crypto is built with -C opt-level=1: its tests (and those of every crate
# that calls it) spend most of their time in the cipher and hash loops, and
# an unoptimized build runs them several times slower. Debug assertions and
# overflow checks stay on, so a wrong shift or a wrapped add still panics.
# That is for a test run only: with STACK_RUSTFLAGS set (the release image of
# stack/cloud/Containerfile does), crypto is built with those flags alone, as
# every other crate is. test.ps1 builds crypto unoptimized; the speed-up is
# for this script.
set -euo pipefail
cd "$(dirname "$0")"

# folder:crate_name:dependencies (comma separated crate names), in build order
CRATES=(
  "no-panic:no_panic:"
  "foreign:foreign:"
  "ui:ui:"
  "ui-state:ui_state:ui"
  "ui-primitives:ui_primitives:ui"
  "ui-terminal:ui_terminal:ui,ui_state"
  "http:http:"
  "http2:http2:"
  "compress:compress:"
  "ws:ws:http,compress"
  "json:json:"
  "csv:csv:"
  "toml:toml:"
  "ui-web:ui_web:ui,ui_state,json"
  "ui-desktop:ui_desktop:foreign,ui,ui_state,json,ui_web,compress"
  "crypto:crypto:foreign"
  "uuid:uuid:crypto"
  "tls:tls:crypto"
  "x509:x509:crypto,tls"
  "http3:http3:crypto,http2"
  "ui-pwa:ui_pwa:json,crypto"
  "image:image:compress"
  "assets:assets:json,crypto,image"
  "datetime:datetime:"
  "jobs:jobs:datetime"
  "runtime:runtime:"
  "server:server:http,http2,runtime"
  "https:https:http,crypto,tls,server,ws"
  "metrics:metrics:http,server,no_panic"
  "client:client:http,ws,server,tls,x509,crypto"
  "middleware:middleware:http,server,compress,no_panic"
  "files:files:http,server,datetime,no_panic"
  "object-store:object_store:crypto,client,files"
  "publish:publish:object_store,files,crypto,datetime"
  "log:log:http,json,server,datetime"
  "app:app:http,json,crypto,assets,server,datetime,files,compress"
  "docs:docs:"
  "bindgen:bindgen:"
  "lsp:lsp:json"
  "session:session:http,crypto,server,no_panic"
  "postgres:postgres:crypto,tls,x509"
  "redis:redis:"
  "mail:mail:"
  "db:db:"
  "migrate:migrate:crypto,postgres,db"
  "auth:auth:http,json,crypto,session,no_panic"
  "notes:notes:ui,http,json,server,crypto,session,db,auth,middleware,https,no_panic"
  "rpc:rpc:http,json,ws,server,client,session"
  "ui-server:ui_server:ui,ui_state,http,server,client,no_panic"
  "ui-live:ui_live:ui,ui_state,ui_web,json,http,ws,server,client"
  "deploy:deploy:"
  "cbindgen:cbindgen:"
  "serverless:serverless:http,json,server,client"
  "gpu-core:gpu_core:"
  "gpu:gpu:gpu_core"
)

# A typo must not report success without running any tests. Check the
# original argument boundaries before creating the build directory.
for crate in "$@"; do
  for spec in "${CRATES[@]}"; do
    if [[ ${spec%%:*} == "$crate" ]]; then
      continue 2
    fi
  done
  printf 'test.sh: unknown crate %q\n' "$crate" >&2
  exit 2
done

# The grammar that the proof of stack/http uses must be the one of rattle/examples/http (http/specs.py).
if [ -f http/specs.py ] && [ -d ../rattle/examples/http ] && command -v python3 > /dev/null; then
  python3 -B http/specs.py
fi

# The example release workflow of app does what app/README.md says (app/release_test.py).
# Only in a whole run: the controls, which name crates, never change it.
if [ $# -eq 0 ] && [ -z "${STACK_BUILD_ONLY:-}" ] && [ -f app/release_test.py ] && command -v python3 > /dev/null; then
  python3 -B app/release_test.py
fi

out=${STACK_OUT:-$(mktemp -d)}
mkdir -p "$out"
want=" $* "
# The crates to build, by name: the named ones and, walking back through the
# list, whatever each of them uses.
needed=" "
for ((i = ${#CRATES[@]} - 1; i >= 0; i--)); do
  IFS=: read -r folder name deps <<< "${CRATES[i]}"
  if [[ $want == *" $folder "* || $needed == *" $name "* ]]; then
    needed+="$name ${deps//,/ } "
  fi
done
rebuilt=" "
for spec in "${CRATES[@]}"; do
  IFS=: read -r folder name deps <<< "$spec"
  if [ $# -gt 0 ] && [[ $needed != *" $name "* ]]; then
    continue
  fi
  externs=()
  stale=
  # Without STACK_REUSE every library is built; with it, only those the change reaches.
  if [ -z "${STACK_REUSE:-}" ] || [ "$folder" = "${STACK_DIRTY:-}" ]; then
    stale=1
  fi
  for dep in ${deps//,/ }; do
    externs+=(--extern "$dep=$out/lib$dep.rlib")
    if [[ $rebuilt == *" $dep "* ]]; then
      stale=1
    fi
  done
  if [ -n "$stale" ]; then
    rebuilt+="$name "
  elif [[ $want == *" $folder "* ]]; then
    printf 'test.sh: STACK_DIRTY=%q does not reach %s, so its tests would run on the clean code\n' "${STACK_DIRTY:-}" "$folder" >&2
    exit 2
  fi
  # STACK_RUSTFLAGS adds flags, e.g. "-C opt-level=3" for a release build.
  flags=(--edition 2024 -D warnings -L "$out" ${externs[@]+"${externs[@]}"} ${STACK_RUSTFLAGS:-})
  # Crypto's own flags only when the caller gave none: rustc takes the last of
  # two equal -C options, so adding them after the caller's would turn a
  # release build into opt-level 1 with debug assertions.
  if [ "$name" = crypto ] && [ -z "${STACK_RUSTFLAGS:-}" ]; then
    flags+=(-C opt-level=1 -C debug-assertions=on)
  fi
  if [ -n "$stale" ]; then
    rustc "${flags[@]}" --crate-type rlib --crate-name "$name" "$folder/src/lib.rs" -o "$out/lib$name.rlib"
  else
    ln -sf "$STACK_REUSE/lib$name.rlib" "$out/lib$name.rlib"
  fi
  if [ -n "${STACK_BUILD_ONLY:-}" ]; then
    :
  elif [ $# -eq 0 ] || [[ $want == *" $folder "* ]]; then
    rustc "${flags[@]}" --test --crate-name "$name" "$folder/src/lib.rs" -o "$out/$name-tests"
    echo "== $folder"
    "$out/$name-tests" -q
  fi
  # The grammar's proofs have to be about the request heads that the tests use (http/README.md).
  # controls.py tests a copy of this folder alone, which has no grammar beside it.
  if [ "$folder" = http ] && [ -d ../rattle/examples/http ]; then
    python3 -B http/heads.py
  fi
  # A crate with a src/main.rs is also a program: build it, linked to its library.
  if [ -n "$stale" ] && [ -f "$folder/src/main.rs" ]; then
    rustc "${flags[@]}" --extern "$name=$out/lib$name.rlib" --crate-type bin --crate-name "$name" "$folder/src/main.rs" -o "$out/$name"
  fi
done
