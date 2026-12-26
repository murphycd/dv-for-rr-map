#!/usr/bin/env bash
# Builds the Derail Valley Museum DLL mod and lays out its mod folder, dv-museum: Info.json, DvMuseum.dll,
# 0Harmony.dll and Harmony's licence.
# Usage: museum/build.sh [parent folder]   puts dv-museum in that folder (default: museum/out/dv-museum).
# A dv-museum folder already there is only overwritten if it's an earlier build of this mod (its Info.json says
# dv/dv-museum), and then only those four files are replaced; anything else in it stays.
# GAMEDIR: your Railroader_Data/Managed folder. Needed on Linux, and anywhere Railroader isn't in Steam's default
# Windows place.
# The version lives in one place, museum/Info.json's "version". The DLL takes it from there, and the built
# Info.json requires that same version or later of the map (dv/dv >=version): the two move together.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
parent="${1:-$here/out}"
out="$parent/dv-museum"
files=(Info.json DvMuseum.dll 0Harmony.dll 0Harmony.LICENSE.txt)

if [ -e "$out" ]; then
    if [ ! -d "$out" ]; then echo "$out exists and isn't a folder; not touching it" >&2; exit 1; fi
    if [ -n "$(ls -A "$out")" ] && ! grep -q '"identifier"[[:space:]]*:[[:space:]]*"dv/dv-museum"' "$out/Info.json" 2>/dev/null; then
        echo "$out isn't an earlier dv-museum build (no Info.json for dv/dv-museum); not touching it" >&2
        exit 1
    fi
fi

bin="$here/bin/Release"
args=(-c Release -nologo -v:q -o "$bin")
if [ -n "${GAMEDIR:-}" ]; then args+=("-p:GameDir=$GAMEDIR"); fi
dotnet build "$here/DvMuseum.csproj" "${args[@]}"

version="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$here/Info.json" | head -1)"
[ -n "$version" ] || { echo "museum/Info.json has no version" >&2; exit 1; }
mkdir -p "$out"
for f in "${files[@]}"; do rm -f "$out/$f"; done
sed -E 's#"dv/dv( [^"]*)?"#"dv/dv >='"$version"'"#' "$here/Info.json" > "$out/Info.json"
grep -q "\"dv/dv >=$version\"" "$out/Info.json" || { echo "museum/Info.json doesn't require dv/dv" >&2; exit 1; }
cp "$bin/DvMuseum.dll" "$bin/0Harmony.dll" "$bin/0Harmony.LICENSE.txt" "$out/"
echo "built $out (version $version):"
ls -l "$out"
