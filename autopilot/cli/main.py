"""Streaming terminal renderer. No agent state lives in the CLI."""

import asyncio
import json
from pathlib import Path

import typer

from autopilot.core.chat import chat_turn
from autopilot.core.events import Error, TextDelta, Usage, WarningEvent
from autopilot.core.messages import GenerationParams
from autopilot.memory.store import ConversationStore
from autopilot.providers import create_provider
from autopilot.settings import Config, load_config

app = typer.Typer(no_args_is_help=True)


async def render(store: ConversationStore, session: str, config: Config, prompt: str) -> bool:
    success = True
    async for event in chat_turn(
        store,
        session,
        create_provider(config),
        config.provider,
        GenerationParams(
            model=config.model, max_tokens=config.max_tokens, temperature=config.temperature
        ),
        prompt,
    ):
        payload = event.payload
        if isinstance(payload, TextDelta):
            typer.echo(payload.text, nl=False)
        elif isinstance(payload, (Error, WarningEvent)):
            typer.echo(f"\n{payload.message}", err=True)
            success = success and not isinstance(payload, Error)
        elif isinstance(payload, Usage):
            typer.echo(
                f"\n[tokens: {payload.input_tokens} in / {payload.output_tokens} out]", err=True
            )
        elif payload.type == "run_finished" and payload.status != "completed":
            success = False
    typer.echo()
    return success


@app.command()
def chat(
    prompt: str | None = typer.Argument(None),
    provider: str | None = typer.Option(None),
    model: str | None = typer.Option(None),
    base_url: str | None = typer.Option(None),
    session: str | None = typer.Option(None),
    database: Path | None = typer.Option(None),
) -> None:
    """Chat interactively or send one prompt. Resume with --session ID."""
    config = load_config(provider=provider, model=model, base_url=base_url, database=database)
    store = ConversationStore(config.database)
    try:
        session = session or store.create((prompt or "New chat")[:80])
        store.head(session)
        typer.echo(f"Session: {session} | {config.provider}/{config.model}", err=True)
        if prompt is not None:
            if not asyncio.run(render(store, session, config, prompt)):
                raise typer.Exit(1)
            return
        typer.echo("/exit, /new, /model PROVIDER MODEL [BASE_URL]")
        while True:
            try:
                line = typer.prompt("You")
            except EOFError, KeyboardInterrupt:
                break
            if line == "/exit":
                break
            if line == "/new":
                session = store.create()
                typer.echo(f"Session: {session}")
            elif line.startswith("/model "):
                parts = line.split(maxsplit=3)
                if len(parts) < 3:
                    typer.echo("Usage: /model PROVIDER MODEL [BASE_URL]")
                    continue
                try:
                    values = config.model_dump()
                    values.update(
                        provider=parts[1],
                        model=parts[2],
                        base_url=parts[3] if len(parts) == 4 else None,
                        api_key_env=None,
                    )
                    config = Config.model_validate(values)
                    typer.echo(f"Using {config.provider}/{config.model}; history retained.")
                except ValueError:
                    typer.echo("Invalid provider or model configuration.", err=True)
            elif line.startswith("/"):
                typer.echo("Unknown command.")
            elif line.strip():
                try:
                    asyncio.run(render(store, session, config, line))
                except KeyboardInterrupt:
                    typer.echo("\nCancelled; conversation retained.")
    finally:
        store.close()


@app.command()
def history(database: Path | None = typer.Option(None)) -> None:
    """List saved conversations."""
    store = ConversationStore(load_config(database=database).database)
    try:
        for session, title in store.sessions():
            typer.echo(f"{session}  {title}")
    finally:
        store.close()


@app.command()
def export(session: str, database: Path | None = typer.Option(None), format: str = "json") -> None:
    """Export the active branch as JSON or Markdown to stdout."""
    if format not in {"json", "markdown"}:
        raise typer.BadParameter("format must be json or markdown")
    store = ConversationStore(load_config(database=database).database)
    try:
        messages = store.history(session)
        if format == "json":
            typer.echo(json.dumps([m.model_dump(mode="json") for m in messages], indent=2))
        else:
            typer.echo("\n\n".join(f"## {m.role}\n\n{m.text}" for m in messages))
    finally:
        store.close()


if __name__ == "__main__":
    app()
