#!/usr/bin/env bash
# Double-click in Finder to install everything youtube-ready-ai needs (macOS).
cd "$(dirname "${BASH_SOURCE[0]}")"
./start.sh --install
echo
read -r -p "Press Return to close this window."
