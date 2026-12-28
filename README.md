# Dexter + Dexterity for Windows

Control Windows apps with Dexter and run browser tasks in an isolated Chrome for Testing session with Dexterity. This unofficial MCP integration exposes five tools to Codex and other MCP clients. Each engine handles its own tasks. If one fails, the action stops.

[Download the Windows release](https://github.com/antuzinski/dexter-windows/releases/latest) · [Инструкция на русском](README.ru.md) · [Update checks](https://github.com/antuzinski/dexter-windows/actions/workflows/upstream.yml)

| Tool | What it does |
| --- | --- |
| `dexter_prepare` | Checks the local Dexter server or starts it. Wait for `ready`. |
| `dexter_click` | Clicks a label in a foreground Windows application. |
| `dexter_scroll` | Scrolls until Windows OCR sees the target. Background mode needs a native scrollbar. |
| `dexter_desktop` | Runs pointer, text, key and wait steps in the foreground. |
| `dexterity_browser` | Opens, observes, acts on and closes a private Chrome session. Each action requires the last observed URL. |

## Install

Use Windows 11 x64, Python 3.13 with the Python launcher, and [Chrome for Testing](https://googlechromelabs.github.io/chrome-for-testing/) with WebGPU. Keep the installation in a writable local folder. Extract the browser to `work/chrome-win64/chrome.exe` or set `DEXTERITY_CHROME` to its absolute executable path in the MCP environment. Setup also detects an existing Chrome for Testing cache.

Download and unpack the [release ZIP](https://github.com/antuzinski/dexter-windows/releases/latest). Open PowerShell in its root. Use Git for the full install. The browser-only install needs no Git.

```powershell
.\setup.ps1 -WithServer
```

Omit `-WithServer` for browser-only use. The full install downloads several GB, including the [Dexter-1 model](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B) and [community Windows backend](https://github.com/Pirog17000/dexter-windows). The default server uses CPU and may be slow. The optional Intel XPU path requires a compatible runtime in `work/dexter-xpu` and `DEXTER_DEVICE=xpu:0`. Keep the model service on loopback. Install the OCR language pack for the language you need.

Setup prints the MCP command and script paths. Use those absolute paths in your MCP client. For Codex, adapt this entry in `config.toml` and restart the client.

```toml
[mcp_servers.dexter_windows]
command = 'C:\Tools\dexter-windows\work\dexter-client-env\Scripts\python.exe'
args = ['C:\Tools\dexter-windows\windows\mcp\dexter_windows.py']
tool_timeout_sec = 150
```

## Verify

```powershell
.\work\dexter-client-env\Scripts\python.exe windows/mcp/test_browser_mcp.py
```

This checks all five tool names, rejects a mismatched URL and verifies exactly one click on localhost. For the native batch test, first call `dexter_prepare` until ready, then run `windows/mcp/test_batch.py` with the same Python. The test mocks keyboard input.

Foreground Windows tools use real input. Ask before taking control. Keep browser tasks in `dexterity_browser`. Use `open` with a URL, then `run` with that exact observed URL and one instruction. Check the result with `observe` before proceeding. End with `close`. Inspect uncertain outcomes before retrying. The extension has page access in its own persistent profile. Do not enter secrets. Use the private profile only for this integration.

## Updates

The [daily workflow](https://github.com/antuzinski/dexter-windows/actions/workflows/upstream.yml) compares stable [Dexter](https://github.com/Steelman-Labs/dexter/releases) and [Dexterity](https://github.com/iamwavecut/Dexterity/releases) releases with [versions.json](versions.json). A new version creates a review branch under `updates/upstream-*`. Review the diff and run Windows tests before merging. See [release instructions](windows/RELEASING.md).

Setup and subsequent MCP launches check this fork’s latest stable release, with a 24-hour cache after success. A newer ZIP is downloaded to `work/updates` and checked against the GitHub release asset SHA-256. No downloaded code is executed. See `work/updates/status.json` or `error.json`. To apply, unpack the verified ZIP in a separate folder, run setup there and switch your MCP paths after testing. Keep your previous folder for rollback.

Use `-NoUpdates` at setup to opt out or create `work/updates.disabled`. Delete that marker to resume. To check now, run `py -3.13 scripts/updates.py --stage`. No Windows service or scheduled task is added by setup.

The source tree retains the earlier Edge example under `outputs/` and the original upstream sources. They are outside the current Windows package. The [original Dexter guide](https://github.com/Steelman-Labs/dexter) covers other platforms. This fork is independent of both upstream projects.
