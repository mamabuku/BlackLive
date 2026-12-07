#!/usr/bin/env python3
"""Cross-platform zero-dependency setup & environment doctor for BlackLive."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
REMOTION_DIR = ROOT_DIR / "remotion"
VENV_DIR = BACKEND_DIR / ".venv"
ENV_FILE = ROOT_DIR / ".env"

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "deepseek": {
        "OPENAI_BASE_URL": "https://api.deepseek.com/v1",
        "OPENAI_MODEL": "deepseek-chat",
    },
    "siliconflow": {
        "OPENAI_BASE_URL": "https://api.siliconflow.cn/v1",
        "OPENAI_MODEL": "deepseek-ai/DeepSeek-V3",
    },
    "openai": {
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "OPENAI_MODEL": "gpt-4o-mini",
    },
    "openrouter": {
        "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
        "OPENAI_MODEL": "deepseek/deepseek-chat",
    },
}


def _venv_python() -> Path:
    if platform.system() == "Windows":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def _npm_bin() -> str:
    return shutil.which("npm") or ("npm.cmd" if platform.system() == "Windows" else "npm")


def check_environment() -> dict[str, Any]:
    py_ver = sys.version_info
    vpy = _venv_python()
    env_vars: dict[str, str] = {}
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            env_vars[k.strip()] = v.strip().strip('"').strip("'")

    has_llm_key = bool(
        env_vars.get("OPENAI_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or env_vars.get("MAGPIE_TOKEN")
        or os.environ.get("MAGPIE_TOKEN")
    )

    checks = {
        "platform": platform.system(),
        "python_version": f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}",
        "python_ok": (py_ver.major, py_ver.minor) >= (3, 10),
        "ffmpeg_ok": shutil.which("ffmpeg") is not None,
        "ffprobe_ok": shutil.which("ffprobe") is not None,
        "node_ok": shutil.which("node") is not None,
        "npm_ok": shutil.which("npm") is not None or shutil.which("npm.cmd") is not None,
        "venv_ok": vpy.is_file(),
        "frontend_dist_ok": (FRONTEND_DIR / "dist" / "index.html").is_file(),
        "remotion_modules_ok": (REMOTION_DIR / "node_modules").is_dir(),
        "env_file_exists": ENV_FILE.is_file(),
        "llm_key_configured": has_llm_key,
    }
    checks["ready_to_run"] = all(
        [
            checks["python_ok"],
            checks["ffmpeg_ok"],
            checks["ffprobe_ok"],
            checks["node_ok"],
            checks["venv_ok"],
            checks["frontend_dist_ok"],
        ]
    )
    return checks


def write_env_file(provider: str, api_key: str, asr_provider: str = "auto") -> Path:
    preset = PROVIDER_PRESETS[provider]
    existing: list[str] = []
    if ENV_FILE.is_file():
        existing = ENV_FILE.read_text(encoding="utf-8").splitlines()

    updates = {
        "OPENAI_BASE_URL": preset["OPENAI_BASE_URL"],
        "OPENAI_API_KEY": api_key.strip(),
        "OPENAI_MODEL": preset["OPENAI_MODEL"],
        "ASR_PROVIDER": asr_provider,
        "ASR_LANGUAGE": "zh",
        "BLACKLIVE_VIDEO_ENCODER": "auto",
    }

    seen: set[str] = set()
    out_lines: list[str] = []
    for raw in existing:
        s = raw.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in updates:
                out_lines.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        out_lines.append(raw)

    for k, v in updates.items():
        if k not in seen:
            out_lines.append(f"{k}={v}")

    ENV_FILE.write_text("\n".join(out_lines).rstrip() + "\n", encoding="utf-8")
    return ENV_FILE


def install_all(china_mirror: bool = False) -> None:
    if not _venv_python().is_file():
        print("=== 创建 Python 虚拟环境 (backend/.venv) ===")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True)

    pip_cmd = [str(_venv_python()), "-m", "pip", "install", "--upgrade", "pip"]
    req_cmd = [str(_venv_python()), "-m", "pip", "install", "-r", str(BACKEND_DIR / "requirements.txt")]
    if china_mirror:
        mirror = ["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"]
        pip_cmd.extend(mirror)
        req_cmd.extend(mirror)

    print("=== 安装后端 Python 依赖 ===")
    subprocess.run(pip_cmd, check=True)
    subprocess.run(req_cmd, check=True)

    npm = _npm_bin()
    npm_flags = ["--registry=https://registry.npmmirror.com"] if china_mirror else []

    print("=== 安装并构建前端 (frontend) ===")
    subprocess.run([npm, "install", *npm_flags], cwd=str(FRONTEND_DIR), check=True)
    subprocess.run([npm, "run", "build"], cwd=str(FRONTEND_DIR), check=True)

    print("=== 安装 Remotion 渲染依赖 (remotion) ===")
    subprocess.run([npm, "install", *npm_flags], cwd=str(REMOTION_DIR), check=True)
    print("=== 安装完成！ ===")


def install_asr(china_mirror: bool = False) -> str:
    """Install platform-appropriate local offline Whisper engine into backend/.venv."""
    if not _venv_python().is_file():
        print("=== 创建 Python 虚拟环境 (backend/.venv) ===")
        subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], check=True)

    is_apple_silicon = platform.system() == "Darwin" and platform.machine().lower() == "arm64"
    pkg = "mlx-whisper" if is_apple_silicon else "faster-whisper"
    cmd = [str(_venv_python()), "-m", "pip", "install", pkg]
    if china_mirror:
        cmd.extend(["-i", "https://pypi.tuna.tsinghua.edu.cn/simple"])

    print(f"=== 安装本地语音转写引擎 ({pkg}) ===")
    subprocess.run(cmd, check=True)
    print(f"=== {pkg} 安装完成！首次转写会自动通过国内镜像下载模型（HF_ENDPOINT=https://hf-mirror.com） ===")
    return pkg


def main() -> int:
    parser = argparse.ArgumentParser(description="BlackLive cross-platform setup & environment doctor")
    parser.add_argument("--check", action="store_true", help="Check system prerequisites and project state")
    parser.add_argument("--json", action="store_true", help="Output --check result as JSON")
    parser.add_argument("--install", action="store_true", help="Install venv, Python deps, frontend build, and Remotion")
    parser.add_argument(
        "--install-asr",
        action="store_true",
        help="Install local offline ASR engine (mlx-whisper on Apple Silicon, faster-whisper elsewhere)",
    )
    parser.add_argument("--china-mirror", action="store_true", help="Use Tsinghua PyPI & npmmirror registries")
    parser.add_argument(
        "--provider",
        choices=sorted(PROVIDER_PRESETS.keys()),
        help="Write LLM provider preset into .env",
    )
    parser.add_argument("--api-key", default="", help="API key to write with --provider (never printed)")
    parser.add_argument(
        "--asr",
        default="auto",
        choices=["auto", "openai", "faster_whisper", "mlx_whisper"],
        help="ASR_PROVIDER value to write with --provider",
    )
    args = parser.parse_args()

    if args.provider:
        if not args.api_key.strip():
            print("错误: 使用 --provider 时必须同时传入 --api-key", file=sys.stderr)
            return 2
        env_path = write_env_file(args.provider, args.api_key, asr_provider=args.asr)
        print(f"已写入 {env_path}（provider={args.provider}, asr={args.asr}）")

    if args.install:
        install_all(china_mirror=args.china_mirror)

    if args.install_asr:
        install_asr(china_mirror=args.china_mirror)

    if args.check or (not args.install and not args.install_asr and not args.provider):
        status = check_environment()
        if args.json:
            print(json.dumps(status, ensure_ascii=False, indent=2))
        else:
            print(f"BlackLive 环境体检 ({status['platform']} / Python {status['python_version']}):")
            for k in (
                "python_ok",
                "ffmpeg_ok",
                "ffprobe_ok",
                "node_ok",
                "npm_ok",
                "venv_ok",
                "frontend_dist_ok",
                "remotion_modules_ok",
                "env_file_exists",
                "llm_key_configured",
                "ready_to_run",
            ):
                mark = "OK" if status[k] else "MISSING"
                print(f"  - {k}: {mark}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
