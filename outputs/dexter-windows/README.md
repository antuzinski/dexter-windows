# Windows setup

Use Windows 11, an interactive user session, Python 3.13 x64 and Microsoft Edge. Run these PowerShell commands from the **repository root**. Keep the two Python environments separate. The model server listens on loopback port 8765. Do not expose it to a network.

## Client

```powershell
py -3.13 -m venv work/dexter-client-env
$client = (Resolve-Path work/dexter-client-env/Scripts/python.exe).Path
& $client -m pip install ./interfaces mss mcp pynput pywin32 numpy pillow winrt-Windows.Media.Ocr winrt-Windows.Globalization winrt-Windows.Graphics.Imaging winrt-Windows.Storage.Streams playwright==1.66.0
```

Playwright supplies the browser transport and bundled Node runtime. Install the Windows OCR language pack for the language you want to detect.

## Local server

If you already run a compatible Dexter-1 server on 127.0.0.1:8765, skip to the demo. Otherwise install the server dependencies and the [community Windows backend](https://github.com/Pirog17000/dexter-windows). The backend is a separate project. Only its Python modules are needed.

```powershell
git clone https://github.com/Pirog17000/dexter-windows.git work/dexter-community
git -C work/dexter-community checkout 9bb4933
py -3.13 -m venv work/dexter-env
$server = (Resolve-Path work/dexter-env/Scripts/python.exe).Path
& $server -m pip install ./interfaces ./server
& ./work/dexter-env/Scripts/hf.exe download SteelmanLabs/Dexter-1-0.8B --local-dir work/dexter-model
& $server outputs/dexter-windows/serve_local.py work/dexter-model --device cpu --community-port work/dexter-community
```

Leave this terminal open. The CPU path can be slow enough to exceed the pointer timeout. The measurements below used Intel XPU. The optional start-dexter.ps1 launcher expects an XPU-enabled PyTorch runtime in work/dexter-xpu and a compatible Intel driver. For a manually started CPU server use the command above. Model weights are [distributed separately](https://huggingface.co/SteelmanLabs/Dexter-1-0.8B).

## Optional WebGPU prediction

The scheduled runner and smoke test prefer [Dexterity 0.2.1](https://github.com/iamwavecut/Dexterity/releases/tag/v0.2.1) when installed. The standalone MCP tools still use the Dexter server. No third-party extension is installed into your personal browser. Chrome for Testing runs on a private Windows desktop with a separate profile. The WebGPU session receives a JPEG crop on a blank canvas. Its predicted pointer events stay inside the adapter. The Edge driver checks the point against the live button and owns the only real click.

Run once from the repository root after client installation. Skip the downloads if the verified files already exist. The model comes from [WaveCut/Dexterity](https://huggingface.co/WaveCut/Dexterity).

```powershell
& $client -m playwright install chromium
Invoke-WebRequest https://github.com/iamwavecut/Dexterity/releases/download/v0.2.1/dexterity-0.2.1.zip -OutFile work/dexterity-0.2.1.zip
if ((Get-FileHash work/dexterity-0.2.1.zip).Hash -ne '2ff4d711396d59a34a06796f713de2372e07400e42e895abd84f193eff50972e') { throw 'Unexpected extension' }
Expand-Archive work/dexterity-0.2.1.zip work/dexterity021
Invoke-WebRequest https://huggingface.co/WaveCut/Dexterity/resolve/main/dexter-tcq3.bin -OutFile work/dexter-tcq3.bin
if ((Get-FileHash work/dexter-tcq3.bin).Hash -ne '39ee61a9cead3a400c0363b0b78c82ca2f88069c205cd132c3a553798f0ef13d') { throw 'Unexpected model' }
```

By default the adapter looks under the Playwright Windows browser cache for Chrome for Testing. Set DEXTERITY_CHROME to its full executable path if needed. The first run imports the weights into the isolated profile and verifies the digest again. Keep the profile closed during automated runs. If startup fails, the model misses the target or inference times out, the adapter can use the original server before input. Keep that server available for local tests. Scheduled live runs can start the configured server on demand. A lost acknowledgement after a click never triggers a second click through the backup.

Recovery checks the saved conversation URL first. If the first send has no saved URL, it opens the Russian history menu when collapsed, checks up to 12 recent links and resumes only on a unique match. Leave the local state in place after an interruption.

## Try one local click

In a second terminal at the repository root run

```powershell
$client = (Resolve-Path work/dexter-client-env/Scripts/python.exe).Path
& $client outputs/dexter-windows/schedule/smoke.py
```

Look for `One verified local message` and zero foreground samples. The test only targets a loopback fixture. The sample driver is specific to the fixture and the Russian GigaChat UI. Adapting it to a different site requires new origin checks, locators and delivery checks.

## Codex MCP

```powershell
codex mcp add dexter_windows -- $client (Resolve-Path outputs/dexter-windows/dexter_windows.py).Path
codex mcp list
```

Start a new Codex session after registration. Try asking Codex to scroll a visible test window down until it sees Shipping Summary.

| Tool | Purpose |
| --- | --- |
| dexter_scroll | Scroll to a text label and check visibility with Windows OCR. |
| dexter_click, dexter_desktop | Use the real foreground pointer for one click or a batch. |
| dexter_act, dexter_chat | Queue a batch or one message for the bound Edge driver. |
| dexter_report, dexter_close | Inspect a run or close the queue. An error can include the send-button crop. |

MCP registration alone does not attach a browser. [The driver](../../work/edge_dex_browser.js) consumes the queue. [The example](schedule/smoke.py) runs it through a local relay. A committed click is never replayed just because a response was lost.

## Official SDK compatibility

With our virtual tab adapter, [Dexter 0.1.2](https://github.com/Steelman-Labs/dexter/releases/tag/v0.1.2) completed three clicks in minimized Edge in 14.25 seconds. The existing client took 15.28 seconds. Both runs included scripted waits, excluded Fast and produced no duplicates. One run each cannot establish a speed advantage. Our legacy server rejected the Windows platform identifier, so both clients used the Linux protocol setting for the virtual screen. The stock Windows adapter uses desktop input. Keep the tab driver for background operation.

## Optional conversation runner

New jobs stay in one tab while the conversation URL settles. Only interrupted jobs need history recovery. Attempt records live in `work/schedule-state/attempts`. Edge is the default. For Chrome, set `$env:DEXTER_CHAT_BROWSER="chrome"` in the runner environment and sign in separately with Chrome using `work/dexter-chrome-chat-profile` as its user data directory.

Run `& $client outputs/dexter-windows/schedule/job.py benchmark` with the server running and a signed-in Codex CLI supporting GPT-6.3 Astra. This uses a local page, three scripted replies and two **billable Codex turns**. The first prompt and excerpts of replies go to Codex for follow-ups. A successful run archives the Codex thread. A failed run leaves it available for inspection.

Live mode is opt-in. The following files belong on your machine only. Use a separate Edge profile, sign in manually, then close that profile before the job starts.

```powershell
& "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe" "--user-data-dir=$PWD\work\dexter-edge-chat-profile" https://giga.chat/
```

1. Set `work/account-proof.json` to `{"profile":"YOUR DISPLAY NAME Профиль"}` using the exact accessible name of the profile link in the Russian menu. Replace older URL-based proof files. Display names can coincide, so dedicate the profile to one account. Missing proof or a sign-in prompt stops the public runner.
2. Run `& $client outputs/dexter-windows/schedule/job.py probe` to check history and locate Send without clicking it. The probe types and clears a temporary draft. Use a server launched from this checkout for live modes. Automatic server startup uses the Intel XPU layout above.
3. Create work/schedule-plan.json with your own dates and prompts, for example `{"2030-01-15":{"at":"12:30","text":"как вырастить базилик дома?"}}`. Times are Moscow time. Use an account you control and check service terms before enabling unattended messages.
4. Run `./outputs/dexter-windows/schedule/install.ps1` to register Dexter-GigaChat in Windows Task Scheduler. Review the triggers before enabling. **Creating work/schedule-state/enabled authorizes actual sends** for due entries. Create its parent directory first. Remove the flag to prevent future runs and disable the task to pause it. Removing the flag does not cancel an in-progress action.

The task checks on sign-in, unlock, resume and every five minutes after the due time until midnight. It requires a logged-in Windows user. It does not wake the machine. Keep local history and state files intact to prevent duplicate sends. Background execution does not provide a security sandbox.

## Measurements

One historical comparison on the development machine, using the same initial question and three scripted replies. The previous run used fixed follow-ups in an existing Codex conversation. The new runner generated two questions in a fresh thread. Times include orchestration. The new runs verified a real account before switching to a local fixture for all sends.

| Run | Seconds | Codex calls | Uncached input | Cached input | Output | Estimated credits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Previous, loaded model | 158.65 | 15 | 27,271 | 2,921,856 | 2,859 | 37.53 |
| New, loaded model | 38.65 | 2 | 18,937 | 16,896 | 61 | 4.02 |
| New, model started from disk | 83.79 | 2 | 18,933 | 16,896 | 55 | 4.01 |

The cold run spent 45.31 seconds starting the model. Both new runs had three verified sends, no duplicates and no foreground samples. The estimated 89% reduction uses [Standard reference rates](https://learn.chatgpt.com/docs/pricing?codex-pricing-plans=individual) of 200, 10 and 1,000 credits per million uncached input, cached input and output tokens. Most of the difference comes from avoiding repeated long contexts. These are historical estimates, not invoice totals or a controlled model-quality comparison.

## Regression tests

```powershell
node work/test_edge_driver.js
& $client outputs/dexter-windows/schedule/test_job.py
& $client outputs/dexter-windows/schedule/test_fast.py
& $client work/test_edge_harness.py
& $client work/verify_player_report.py
```

The last two use a running model server. The JavaScript tests require Node.js.

## Credits and licensing

Unofficial fork of [Steelman Labs Dexter](https://github.com/Steelman-Labs/dexter). The bundled dexter_base and dexter_win modules come from [PR 3](https://github.com/Steelman-Labs/dexter/pull/3) at ba0a02b and [PR 10](https://github.com/Steelman-Labs/dexter/pull/10) at 5487ea5. [PR 7](https://github.com/Steelman-Labs/dexter/pull/7) inspired reporting images on error. See the [Apache 2.0 license](LICENSE.dexter). The separate Windows server backend is maintained by [Pirog17000](https://github.com/Pirog17000/dexter-windows).
