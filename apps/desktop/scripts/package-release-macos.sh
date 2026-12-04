#!/bin/bash
# Package a built app with an explicit signing identity. "-" selects ad-hoc signing.
set -euo pipefail
if [[ $# != 3 ]]; then
  echo "Usage: $0 Sift.app output-directory signing-identity" >&2
  exit 2
fi
bundle=$1
output=$2
identity=$3
[[ -n "$identity" && -f "$bundle/Contents/Info.plist" ]]
version=$(/usr/libexec/PlistBuddy -c "Print CFBundleShortVersionString" "$bundle/Contents/Info.plist")
arch=$(lipo -archs "$bundle/Contents/MacOS/sift")
[[ "$arch" == arm64 && "$(lipo -archs "$bundle/Contents/MacOS/sift-engine")" == "$arch" ]]
file="Sift-${version}-macOS-${arch}.zip"
mkdir -p "$output"
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
ditto "$bundle" "$stage/Sift.app"
flags=(--timestamp --options runtime)
if [[ "$identity" == "-" ]]; then
  flags=(--timestamp=none)
fi
codesign --force --sign "$identity" "${flags[@]}" --identifier org.siftlab.desktop.engine "$stage/Sift.app/Contents/MacOS/sift-engine"
codesign --force --sign "$identity" "${flags[@]}" --identifier org.siftlab.desktop "$stage/Sift.app"
codesign --verify --deep --strict "$stage/Sift.app"
ditto -c -k --keepParent "$stage/Sift.app" "$stage/$file"
ditto -x -k "$stage/$file" "$stage/unpacked"
codesign --verify --deep --strict "$stage/unpacked/Sift.app"
codesign --verify --strict "$stage/unpacked/Sift.app/Contents/MacOS/sift-engine"
(cd "$stage" && shasum -a 256 "$file" > SHA256SUMS)
mv "$stage/$file" "$stage/SHA256SUMS" "$output/"
