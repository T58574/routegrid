# RouteGrid

Multi-provider AI agent orchestrator, model router, and web control dashboard built with Python and vanilla JavaScript. Manages daily request/token quotas across LLM providers, integrates Model Context Protocol (MCP) servers, and exposes CLI TUI, Web UI, and Telegram interfaces.

## Architecture

```text
main.py                 # Entrypoint (CLI / Web / Telegram interfaces)
config.py               # Environment-based provider and runtime configuration
core/                   # Agent orchestrator, sessions, token/quota tracker
providers/              # Multi-provider adapters (Groq, Gemini, Cerebras, OpenRouter, SambaNova, Mistral, Cloudflare)
mcp_client/             # MCP client manager
mcp_servers/            # Built-in MCP servers (model_selector, auto_router)
mcp_factory/            # Dynamic MCP server scaffolding
interfaces/             # Web server, Telegram bot interface
cli/                    # Terminal UI and network utilities
tools/                  # Built-in agent tools
memory/                 # Persistent session and core memory
data/                   # YAML routing, roles, pipelines, and hooks configs
web/                    # Browser dashboard (chat, provider quotas, marketplace UI)
tests/                  # Pytest unit and integration test suite
```

## Quick Start

Requires Python `3.11+`.

```bash
git clone https://github.com/T58574/routegrid.git
cd routegrid

python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Configure provider API keys via environment variables or .env
python main.py
```

## Testing

```bash
pytest
```

## License

MIT. See [LICENSE](LICENSE).
