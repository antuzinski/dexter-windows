import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path
from unittest.mock import patch

from versions import DEXTER


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--community-port", required=True, type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--xpu-runtime", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    options = parser.parse_args()
    sys.path.insert(0, str((options.community_port / "win").resolve(strict=True)))
    os.environ["DEXTER_HOME"] = str(options.checkpoint.resolve().parent)
    os.environ["HF_HUB_OFFLINE"] = "1"

    dll_directories = []
    if options.device.startswith("xpu"):
        if options.xpu_runtime is None:
            parser.error("--xpu-runtime is required for an XPU device")
        runtime = options.xpu_runtime.resolve(strict=True)
        sys.path.insert(0, str(runtime))
        for directory in (runtime / "Library" / "bin", runtime / "bin"):
            if directory.is_dir():
                dll_directories.append(os.add_dll_directory(directory))
                os.environ["PATH"] = str(directory) + os.pathsep + os.environ["PATH"]

    update = options.checkpoint.parent / "runtime"
    sys.path[:0] = [str(update / "lib"), str(update / "src/src/server")]
    import dexter_server
    import torch
    import vla_client

    assert update.resolve() in Path(dexter_server.__file__).resolve().parents
    assert update.resolve() in Path(vla_client.__file__).resolve().parents
    print("Dexter", DEXTER, dexter_server.__file__, vla_client.__file__, flush=True)
    from dexter_server import runner as upstream_runner
    from dexter_server.server import load_model_settings, read_key, serve_until_stopped
    from dexter_win.serve import FAST, allow_config_reread, load_runner

    logging.basicConfig(level=logging.INFO, force=True)
    if options.device.startswith("xpu") and not torch.xpu.is_available():
        raise RuntimeError("Intel XPU is unavailable in the selected PyTorch runtime")
    model = upstream_runner.require_model_dir(options.checkpoint.resolve())
    allow_config_reread()
    with patch("dexter_server.runner.download_model_dir", return_value=model):
        if options.device == "cpu":
            # The upstream GPU backend sets one CPU thread in the inference worker.
            upstream_runner.bind_thread = lambda device: torch.set_num_threads(8)
        runner = load_runner(options.device, FAST)
    logging.info("Loaded Dexter-1 on %s", options.device)
    asyncio.run(
        serve_until_stopped(
            runner,
            load_model_settings(model / "model_settings.json"),
            read_key(),
            "127.0.0.1",
            options.port,
            None,
        )
    )


if __name__ == "__main__":
    main()
