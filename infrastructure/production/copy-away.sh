#!/bin/sh
# Copies each new backup to a storage bucket, over a link that can only add files. Backups are encrypted already.
set -eu
[ $# -eq 2 ] && [ -d "$1" ] && [ -r "$2" ] || { echo "Use: $0 /srv/iot-backups /etc/iot-copy-link
  1  the folder with the backups
  2  a file, readable by root only, that holds the secret link to the bucket and ends with /o/" >&2; exit 2; }
link=$(cat "$2")
case $link in https://*/o/|http://127.0.0.1:*/o/) ;; *) echo "The link in $2 must begin with https:// and end with /o/." >&2; exit 2;; esac
done_list=$1/.copied
touch "$done_list"
failed=0
for file in "$1"/platform-*.tar.age; do
  [ -e "$file" ] || { echo "There is no backup in $1 yet." >&2; exit 1; }
  name=$(basename "$file")
  grep -qxF "$name" "$done_list" && continue
  # The link goes in through standard input, so that other users of this machine do not see it in the list of programs.
  if printf 'url = "%s%s"\n' "$link" "$name" | curl -fsS --retry 3 --max-time 3600 -T "$file" -o /dev/null -K -; then
    echo "$name" >> "$done_list"
    echo "Copied $name"
  else
    echo "Could not copy $name" >&2
    failed=1
  fi
done
exit $failed
