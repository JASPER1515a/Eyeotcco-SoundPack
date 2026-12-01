#!/bin/sh
set -eu

package_dir=$(CDPATH= cd "$(dirname "$0")" && pwd -P)
bank=Eopneunbyeol.dls
destination="${HOME:?}/Library/Application Support/Eyeotcco/SoundPacks/Eopneunbyeol"
expected='@PACK_SHA256@'

mkdir -p "$destination"
temporary=$(mktemp "$destination/.soundpack.XXXXXXXX")
trap 'rm -f "$temporary"' EXIT
trap 'exit 1' HUP INT TERM
cp "$package_dir/soundpack/$bank" "$temporary"
digest=$(shasum -a 256 < "$temporary")
if [ "${digest%% *}" != "$expected" ]; then
    printf '%s\n' '사운드팩 파일의 SHA-256 값이 배포본과 다릅니다. ZIP을 다시 받아 주세요.' >&2
    exit 1
fi
# Rename on the same volume, so the editor can see only a complete bank.
if [ -d "$destination/$bank" ]; then
    printf '%s\n' "설치할 파일 위치에 폴더가 있습니다: $destination/$bank" >&2
    exit 1
fi
mv -f "$temporary" "$destination/$bank"
printf '%s\n' "없는별 사운드팩 @PACK_VERSION@ 설치 완료" "$destination/$bank"
printf '%s\n' '이엇꼬 1.5.2에서는 README의 순서대로 이 파일을 음원으로 지정하고 다시 실행해 주세요.'
