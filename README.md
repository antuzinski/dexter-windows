# Dexter for Windows · Background Edge automation

**Let Dexter click in a minimized Microsoft Edge window while you keep using your mouse and keyboard.** This unofficial Windows fork adds a local MCP server for Codex, an Edge driver and a Windows Task Scheduler example to [Steelman Labs’ Dexter-1](https://github.com/Steelman-Labs/dexter).

**New in the scheduled runner** · [Dexterity Fast on WebGPU](outputs/dexter-windows/README.md#optional-webgpu-prediction) can predict clicks from button crops in a separate Chrome for Testing profile. Edge keeps the signed-in tab. The local Dexter server is a fallback before the click. If a conversation link is missing, the runner opens the history menu and checks for a unique match.

[Windows setup and tests](outputs/dexter-windows/README.md) · [По-русски](README.ru.md) · [Original Dexter documentation](#dexter-1)

### What happens when you ask it to click Send?

1. The driver checks the tab, the draft and the target button. It captures a small crop around the button.
2. Dexter runs locally and predicts the click coordinates. The driver checks that the point still hits the intended button before sending input to that tab.
3. The driver checks the conversation for delivery. If the result is uncertain, it checks history before allowing another attempt.

The included **local demo** opens its own Edge profile on a separate Windows desktop. It sends one message to a local test page, reloads it and verifies a single copy. You can try it without a chat account or Codex. The GigaChat example adds two contextual follow-ups using Codex and archives the completed Codex thread.

| Capability | Scope |
| --- | --- |
| Background browser input | Minimized Edge on a separate desktop. A failed capture can briefly restore the isolated window. |
| Desktop clicks and action batches | Foreground Windows apps. These tools use real system input. |
| Scroll until text appears | Windows OCR checks the requested text. Background scrolling requires a compatible native scrollbar. |

**Why move the browser loop out of Codex?** In one three-message replay, Codex calls fell from 15 to 2. At the same reference rates, estimated credit usage fell by 89%. [Test conditions and limitations](outputs/dexter-windows/README.md#measurements) include cache effects and startup time. The replay used scripted replies and does not predict savings for every task.

The original instructions below describe the upstream project. For Windows, start with the [fork guide](outputs/dexter-windows/README.md).

---

# Dexter-1

Dexter-1 is a 0.8B vision-language-action model for computer use.

You can prompt it to perform simple mouse actions in any graphical user interface: moving the cursor, left and right click, double click, drag-and-drop and scroll. It requires a client to send a stream of frames and mouse states, and a server to produce model predictions. 

The weights are on Hugging Face at [SteelmanLabs/Dexter-1-0.8B](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B).

Read the release post for details: [Dexter-1 0.8B](https://steelmanlabs.com/blog/dexter-1-08b).

## Quick start

Tell your agent:
```
Please install Steelman-Labs/dexter, I want to try it
```

## Installing the MCP and client

#### Claude Code

```
claude plugin marketplace add Steelman-Labs/dexter
claude plugin install dexter@dexter
```

Then restart Claude Code.

#### Codex

```
codex plugin marketplace add Steelman-Labs/dexter
codex plugin add dexter@dexter
```

#### Pi

```
pi install git:github.com/Steelman-Labs/dexter
pi mcp add dexter --env DEXTER_SERVER_URL=ws://127.0.0.1:8765/ws -- sh ~/.pi/agent/git/github.com/Steelman-Labs/dexter/plugin/bin/run-dexter-mcp.sh ~/.pi/agent/dexter
```

Add `--env DEXTER_API_KEY=<key>` when a key is required.

## Running the server

Serving Dexter-1 requires a server producing model predictions and a special client.

### Local Mac

On a Mac with Apple silicon you can quickly try the model by serving locally via MLX.

The simplest way is to ask your agent to click something. In the setup form that asks where the model runs, pick the Mac option.

Alternatively, run the server with this command:
```
cd server
uv sync
uv run dexter-server serve --host 127.0.0.1 --port 8765 --device mlx
```

The MLX path produces 700ms+ of round-trip latency, which the model was not trained to deal with. Some gestures might fail and overall quality is not great. But it's enough to try.

### GPU on RunPod

Run the pytorch server on any 4090-class GPU.

Runpod example:
```
runpodctl pod create --gpu-id "NVIDIA GeForce RTX 4090" --image runpod/pytorch:1.0.3-cu1281-torch291-ubuntu2404 --ports '8765/tcp,22/tcp'
```

Then on the pod:
```
git clone https://github.com/Steelman-Labs/dexter
cd dexter/server
uv sync
uv run dexter-server serve --host 0.0.0.0 --port 8765 --device cuda:0
```

Connect to `ws://<RUNPOD_PUBLIC_IP>:<RUNPOD_TCP_PORT_8765>/ws`.

Important: make sure to expose a TCP port over the usual HTTP.

### GPU on Windows

The pytorch server also runs on Windows with an NVIDIA GPU. The torch wheel that `uv sync` takes from PyPI has no CUDA there, so replace it:
```
cd server
uv sync
uv pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu128 --reinstall-package torch --reinstall-package torchvision
uv run --no-sync dexter-server serve --host 127.0.0.1 --port 8765 --device cuda:0
```

The client and the MCP in this repository are for macOS only.

## Development

```
uv sync
uv run pytest
cd server && uv sync && uv run pytest
```

## License

Apache 2.0.
