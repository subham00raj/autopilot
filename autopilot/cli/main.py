"""Streaming terminal renderer. No agent state lives in the CLI."""

import asyncio
import json
from pathlib import Path

import typer

from autopilot.core.chat import chat_turn
from autopilot.core.events import Error, TextDelta, ToolFinished, Usage, WarningEvent
from autopilot.core.messages import GenerationParams
from autopilot.memory.store import ConversationStore
from autopilot.providers import create_provider
from autopilot.settings import Config, load_config
from autopilot.tools.runtime import ApprovalRequest, ToolRuntime
from autopilot.tools.safety import PermissionPolicy

app = typer.Typer(no_args_is_help=True)


def make_runtime(config: Config) -> ToolRuntime:
    return ToolRuntime(
        config.workspace,
        policy=PermissionPolicy(mode=config.permission_mode, allow=config.allow, deny=config.deny),
        audit_path=config.audit_path,
        timeout=config.tool_timeout,
        output_limit=config.tool_output_limit,
        memory_mb=config.tool_memory_mb,
        env_allowlist=config.env_allowlist,
    )


async def approval(request: ApprovalRequest) -> bool:
    typer.echo(f"\nApproval required: {request.name}\n{request.preview}", err=True)
    try:
        return typer.confirm("Allow this exact action?", default=False)
    except EOFError, typer.Abort:
        return False


async def render(
    store: ConversationStore,
    session: str,
    config: Config,
    prompt: str,
    runtime: ToolRuntime | None = None,
) -> bool:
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
        runtime=runtime,
        approve=approval,
        max_iterations=config.max_iterations,
        token_budget=config.token_budget,
        cost_budget_usd=config.cost_budget_usd,
        cost_rates=(config.input_cost_per_million, config.output_cost_per_million)
        if config.input_cost_per_million is not None and config.output_cost_per_million is not None
        else None,
    ):
        payload = event.payload
        if isinstance(payload, TextDelta):
            typer.echo(payload.text, nl=False)
        elif isinstance(payload, (Error, WarningEvent)):
            typer.echo(f"\n{payload.message}", err=True)
            success = success and not isinstance(payload, Error)
        elif isinstance(payload, ToolFinished):
            status = "error" if payload.is_error else "done"
            typer.echo(
                f"\n[{payload.name}: {status}, {payload.duration_ms:.0f} ms]\n{payload.content}",
                err=True,
            )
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
    workspace: Path | None = typer.Option(None),
    permissions: str | None = typer.Option(None, help="ask, accept_edits, auto, read_only"),
) -> None:
    """Chat interactively or send one prompt. Resume with --session ID."""
    config = load_config(
        workspace,
        provider=provider,
        model=model,
        base_url=base_url,
        database=database,
        permission_mode=permissions,
    )
    store = ConversationStore(config.database)
    runner = asyncio.Runner()
    runtime = make_runtime(config)
    try:
        session = session or store.create((prompt or "New chat")[:80])
        store.head(session)
        typer.echo(f"Session: {session} | {config.provider}/{config.model}", err=True)
        if prompt is not None:
            if not runner.run(render(store, session, config, prompt, runtime)):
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
                runner.run(runtime.close())
                runtime = make_runtime(config)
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
                    runner.run(render(store, session, config, line, runtime))
                except KeyboardInterrupt:
                    typer.echo("\nCancelled; conversation retained.")
    finally:
        runner.run(runtime.close())
        runner.close()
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


@app.command()
def serve(
    port: int = typer.Option(8765, min=1024, max=65535),
    workspace: Path | None = typer.Option(None),
    database: Path | None = typer.Option(None),
    provider: str | None = typer.Option(None),
    model: str | None = typer.Option(None),
    base_url: str | None = typer.Option(None),
) -> None:
    """Serve the authenticated web UI on 127.0.0.1."""
    import socket

    import uvicorn

    from autopilot.server.app import create_app

    config = load_config(
        workspace, database=database, provider=provider, model=model, base_url=base_url
    )
    app_instance = create_app(config)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    for candidate in range(port, min(port + 20, 65536)):
        try:
            sock.bind(("127.0.0.1", candidate))
            break
        except OSError:
            continue
    else:
        sock.close()
        raise typer.BadParameter("No available local port in the requested range")
    actual_port = sock.getsockname()[1]
    typer.echo(f"Autopilot: http://127.0.0.1:{actual_port}/#token={app_instance.state.token}")
    try:
        uvicorn.Server(
            uvicorn.Config(app_instance, host="127.0.0.1", port=actual_port, access_log=False)
        ).run(sockets=[sock])
    finally:
        sock.close()


if __name__ == "__main__":
    app()
