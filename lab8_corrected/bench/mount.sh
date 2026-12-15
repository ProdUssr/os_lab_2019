#!/usr/bin/env bash
set -euo pipefail
tool=${1:?s3fs or goofys}
case "$tool" in s3fs|goofys) ;; *) exit 2 ;; esac
: "${LAB_HOME:?}" "${BUCKET:?}" "${ENDPOINT:?}" "${AWS_ACCESS_KEY_ID:?}" "${AWS_SECRET_ACCESS_KEY:?}"
mnt="$LAB_HOME/$tool"
mkdir -p "$mnt" "$LAB_HOME/cache"
if mountpoint -q "$mnt"; then fusermount3 -u "$mnt"; fi
if [[ ${2:-} == stop ]]; then exit; fi
if [[ -n $(ls -A "$mnt") ]]; then echo "mount directory must be empty" >&2; exit 1; fi
if [[ $tool == s3fs ]]; then
    # Every remount gets a fresh private cache. Delete only our preceding cache after unmount.
    cache="$LAB_HOME/cache"
    if [[ -f "$cache/current" ]]; then
        read -r previous < "$cache/current"
        if [[ $previous =~ ^client\.[a-zA-Z0-9]+$ ]]; then rm -rf -- "$cache/$previous"; fi
    fi
    dir=$(mktemp -d "$cache/client.XXXXXXXX")
    basename "$dir" > "$cache/current"
    s3fs "$BUCKET" "$mnt" -o url="$ENDPOINT" -o use_path_request_style \
        -o endpoint="$AWS_DEFAULT_REGION" -o use_cache="$dir" -o tmpdir="$dir" -o umask=077
else
    goofys --endpoint "$ENDPOINT" --region "$AWS_DEFAULT_REGION" "$BUCKET" "$mnt"
fi
for ((i=0;i<100;i++)); do mountpoint -q "$mnt" && exit 0; sleep .1; done
echo "mount failed: $tool" >&2
exit 1

