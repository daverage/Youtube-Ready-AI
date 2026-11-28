"""``python -m youtube_ready`` works even when pip's script folder isn't on PATH.

    python -m youtube_ready setup            # check this computer, install Ollama + model
    python -m youtube_ready web              # start the web app
    python -m youtube_ready video.mp4 ...    # the CLI
"""
from __future__ import annotations

import sys


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "setup":
        from youtube_ready.cli import setup_main

        setup_main.main(args=args[1:], prog_name="python -m youtube_ready setup")
    elif args and args[0] == "web":
        from youtube_ready.web.server import cli_main

        cli_main.main(args=args[1:], prog_name="python -m youtube_ready web")
    else:
        from youtube_ready.cli import main as cli

        cli.main(args=args, prog_name="python -m youtube_ready")


if __name__ == "__main__":
    main()
