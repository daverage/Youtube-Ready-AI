from __future__ import annotations

import sys

import click

from youtube_ready import __version__
from youtube_ready.pipeline import run_pipeline
from youtube_ready.transcribe import QUALITY_PRESETS


def _progress(message: str) -> None:
    click.echo(f"PROGRESS: {message}")
    sys.stdout.flush()


@click.command()
@click.version_option(version=__version__)
@click.argument("input_path", type=click.Path(exists=True, dir_okay=False, path_type=str))
@click.option(
    "--output-root",
    type=click.Path(file_okay=False, path_type=str),
    default="youtube-ready-output",
    show_default=True,
)
@click.option("--quality", type=click.Choice(sorted(QUALITY_PRESETS)), default="balanced", show_default=True)
@click.option("--whisper-model", default=None, help="Override the Whisper model name or local model path.")
@click.option("--language", default=None, help="Spoken language code, such as en; auto-detected by default.")
@click.option("--translate", is_flag=True, help="Translate speech to English while transcribing.")
@click.option(
    "--metadata-model",
    default="auto",
    show_default=True,
    help="Local model name for chapters/metadata. 'auto' picks the best installed model for this machine "
    "(see `youtube-ready-setup`).",
)
@click.option(
    "--metadata-backend",
    type=click.Choice(["ollama", "mlx"]),
    default="ollama",
    show_default=True,
    help="Local runtime to use for semantic chapters and metadata. 'mlx' runs a Hugging Face model "
    "in-process via Apple's MLX framework (Apple Silicon only).",
)
@click.option("--ai/--no-ai", default=True, help="Use a local model for semantic chapters and metadata.")
@click.option("--context", default=None, help="Optional topic, audience, or channel context for the metadata.")
@click.option("--thumbnails/--no-thumbnails", default=False, help="Extract candidate frames and propose thumbnail ideas.")
@click.option(
    "--thumbnail-style",
    type=click.Choice(["clear", "balanced", "bold"]),
    default="balanced",
    show_default=True,
    help="Thumbnail style intent: clear and informative, balanced, or bold/browse-first.",
)
def main(
    input_path: str,
    output_root: str,
    quality: str,
    whisper_model: str | None,
    language: str | None,
    translate: bool,
    metadata_model: str,
    metadata_backend: str,
    ai: bool,
    context: str | None,
    thumbnails: bool,
    thumbnail_style: str,
) -> None:
    """Create a complete YouTube publishing package from INPUT_PATH."""
    try:
        result = run_pipeline(
            input_path,
            output_root=output_root,
            quality=quality,
            whisper_model=whisper_model,
            language=language,
            translate=translate,
            metadata_model=metadata_model if ai else None,
            metadata_backend=metadata_backend,
            context=context,
            thumbnails=thumbnails,
            thumbnail_style_intent=thumbnail_style,
            on_progress=_progress,
        )
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as exc:
        raise click.ClickException(str(exc)) from exc

    click.echo(f"Output: {result.output_dir}")
    click.echo(f"Transcript segments: {len(result.transcript.segments)}")
    click.echo(f"Metadata source: {result.metadata.source}")
    if result.metadata.fallback_reason:
        click.echo(f"Note: {result.metadata.fallback_reason}")
    if result.thumbnails:
        click.echo(f"Thumbnail ideas source: {result.thumbnails.source}")
        if result.thumbnails.fallback_reason:
            click.echo(f"Note: {result.thumbnails.fallback_reason}")


if __name__ == "__main__":
    main()


@click.command()
@click.option("--backend", type=click.Choice(["ollama", "mlx"]), default="ollama", show_default=True)
@click.option("--yes", "-y", is_flag=True, help="Download the recommended model without asking.")
@click.option("--check", is_flag=True, help="Only report status; never download anything.")
def setup_main(backend: str, yes: bool, check: bool) -> None:
    """Check this computer, install Ollama if needed, and download the recommended model."""
    from youtube_ready.ai_runtime import PULL, ollama_install_command, setup_status, start_ollama_install, start_pull

    status = setup_status(backend)
    rec = status["recommendation"]
    hw = rec["hardware"]
    gpu = hw["gpu_name"] or "none detected"
    click.echo(f"Computer: {hw['os']} {hw['machine']}, {hw['ram_gb']:g} GB RAM, GPU: {gpu}"
               + (f" ({hw['vram_gb']:g} GB)" if hw["vram_gb"] else ""))
    ffmpeg = status["ffmpeg"]
    click.echo(f"FFmpeg:   {'ok (' + ffmpeg['source'] + ')' if ffmpeg['available'] else 'MISSING - thumbnails will be skipped'}")
    click.echo(f"Whisper:  {status['transcription']['label']}")
    click.echo(f"Recommended model: {rec['label']} -> {rec['model']} (~{rec['download_gb']} GB)")
    click.echo(f"  {rec['reason']}")

    if backend == "ollama" and not status["ollama_installed"]:
        hint = status["install_hint"]
        click.echo("\nOllama (the free local AI runtime) is not installed. The app works without it, using rule-based titles/chapters.")
        command = ollama_install_command(interactive=True)
        if command is None or check:
            click.echo(f"To enable AI: {hint['text']}\n  {hint['url']}\n  or: {hint['command']}")
            click.echo("Then run `youtube-ready-setup` again.")
            return
        if not yes and not click.confirm("Install Ollama now?", default=True):
            return
        click.echo("Installing Ollama...")
        result = start_ollama_install(wait=True, interactive=True)
        click.echo(f"  {result['message']}")
        if result["status"] != "done":
            raise click.ClickException("Ollama install failed; see the message above.")
        status = setup_status(backend)
    if status["recommended_installed"]:
        click.echo("\nThe recommended model is installed. You're all set.")
        return
    if status["auto_model"]:
        click.echo(f"Currently 'auto' would use: {status['auto_model']}")
    if check:
        return
    if not yes and not click.confirm(f"\nDownload {rec['model']} now?", default=True):
        return
    click.echo("Downloading (this can take a while)...")
    last = ""
    import threading

    thread = threading.Thread(target=lambda: start_pull(backend, rec["model"], wait=True), daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(1.0)
        state = PULL.as_dict()
        line = f"  {state['message']}" + (f" {state['percent']}%" if state["percent"] is not None else "")
        if line != last:
            click.echo(line)
            last = line
    if PULL.status != "done":
        raise click.ClickException(PULL.message or "download failed")
    click.echo(f"Done. {rec['model']} is ready; `--metadata-model auto` (the default) will use it.")
