"""End-to-end tests for WorkBuddy expert package zero-dependency Python scripts."""

from __future__ import annotations

import ast
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

STUDIO_ROOT = Path(__file__).resolve().parent.parent.parent
SKILL_ROOT = STUDIO_ROOT / "workbuddy-expert" / "blacklive-director" / "skills" / "blacklive"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
DEMO_TRANSCRIPT = SKILL_ROOT / "assets" / "demo_transcript.json"

SCRIPT_NAMES = [
    "qianchuan_audit.py",
    "transcript_kit.py",
    "export_kit.py",
    "blacklive_cli.py",
]


def _run_py_isolated(script_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run script with `python3 -S -B` (no site-packages, no __pycache__) to prove 0 third-party dependencies."""
    cmd = [sys.executable, "-S", "-B", str(SCRIPTS_DIR / script_name), *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def test_scripts_only_import_stdlib_and_run_under_python_s() -> None:
    allowed_local = {"qianchuan_audit"}
    stdlib_names = set(sys.stdlib_module_names) | {"__future__"}

    for name in SCRIPT_NAMES:
        path = SCRIPTS_DIR / name
        assert path.is_file(), f"Missing script: {path}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in stdlib_names or top in allowed_local, f"{name} imports non-stdlib module: {top}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    top = node.module.split(".")[0]
                    assert top in stdlib_names or top in allowed_local, f"{name} imports non-stdlib module: {top}"

        proc = _run_py_isolated(name, "--help")
        assert proc.returncode == 0, f"{name} --help failed under -S:\n{proc.stderr}"


def test_blacklive_cli_synced_with_repo_root() -> None:
    root_cli = (STUDIO_ROOT / "scripts" / "blacklive_cli.py").read_text(encoding="utf-8")
    expert_cli = (SCRIPTS_DIR / "blacklive_cli.py").read_text(encoding="utf-8")
    assert expert_cli == root_cli


def test_demo_transcript_structure_and_planted_signals() -> None:
    assert DEMO_TRANSCRIPT.is_file()
    size_bytes = DEMO_TRANSCRIPT.stat().st_size
    assert 4000 <= size_bytes <= 10000, f"Unexpected demo_transcript.json size: {size_bytes} bytes"

    data = json.loads(DEMO_TRANSCRIPT.read_text(encoding="utf-8"))
    segs = data.get("segments")
    assert isinstance(segs, list) and len(segs) >= 30
    assert 170.0 <= float(data.get("duration_sec", 0)) <= 190.0

    prev_end = -1.0
    full_text_parts: list[str] = []
    for seg in segs:
        assert {"id", "start", "end", "text"} <= set(seg.keys())
        assert seg["end"] > seg["start"] >= prev_end
        prev_end = seg["end"]
        full_text_parts.append(seg["text"])
    full_text = "\n".join(full_text_parts)

    # Planted greeting/inventory opener, prohibited words, and e-commerce homophone typos
    opening = " ".join(s["text"] for s in segs[:4])
    assert "欢迎" in opening and ("售罄" in opening or "别拍了" in opening)
    for bad in ("全网最低", "100%", "永不褪色"):
        assert bad in full_text, f"Missing planted prohibited word: {bad}"
    for typo in ("小黄测", "运飞险"):
        assert typo in full_text, f"Missing planted typo: {typo}"


def test_transcript_kit_parses_all_formats_fixes_typos_and_compresses(tmp_path: Path) -> None:
    # 1) Parse demo_transcript.json and fix homophone typos
    cleaned_json = tmp_path / "cleaned_transcript.json"
    p_parse = _run_py_isolated(
        "transcript_kit.py",
        "parse",
        "--input",
        str(DEMO_TRANSCRIPT),
        "--out",
        str(cleaned_json),
    )
    assert p_parse.returncode == 0, p_parse.stderr
    parse_summary = json.loads(p_parse.stdout)
    assert parse_summary["segment_count"] >= 30
    assert parse_summary["typo_fix_count"] >= 5

    cleaned = json.loads(cleaned_json.read_text(encoding="utf-8"))
    assert "小黄测" not in cleaned["text"]
    assert "运飞险" not in cleaned["text"]
    assert "优汇券" not in cleaned["text"]
    assert "列节" not in cleaned["text"]
    assert "小黄车" in cleaned["text"]
    assert "运费险" in cleaned["text"]
    assert "优惠券" in cleaned["text"]

    # 2) Compress to compact [0.0-8.0s] lines
    compact_txt = tmp_path / "compact.txt"
    p_comp = _run_py_isolated(
        "transcript_kit.py",
        "compress",
        "--input",
        str(DEMO_TRANSCRIPT),
        "--window",
        "8",
        "--out",
        str(compact_txt),
    )
    assert p_comp.returncode == 0, p_comp.stderr
    lines = [ln for ln in compact_txt.read_text(encoding="utf-8").splitlines() if ln.startswith("[")]
    assert 12 <= len(lines) <= 25
    assert lines[0].startswith("[0.0-")
    body = "\n".join(lines)
    assert "小黄测" not in body and "运飞险" not in body and "小黄车" in body

    # 3) Parse .srt, .vtt, .txt formats
    srt_file = tmp_path / "sample.srt"
    srt_file.write_text(
        "1\n00:00:00,000 --> 00:00:04,500\n拍下方小黄测1号列节\n\n"
        "2\n00:00:04,500 --> 00:00:09,000\n送运飞险领优汇券\n",
        encoding="utf-8",
    )
    p_srt = _run_py_isolated("transcript_kit.py", "parse", "--input", str(srt_file))
    assert p_srt.returncode == 0, p_srt.stderr
    srt_data = json.loads(p_srt.stdout)
    assert len(srt_data["segments"]) == 2
    assert srt_data["segments"][0]["text"] == "拍下方小黄车1号链接"
    assert srt_data["segments"][1]["text"] == "送运费险领优惠券"

    vtt_file = tmp_path / "sample.vtt"
    vtt_file.write_text(
        "WEBVTT\n\n00:01.000 --> 00:05.250\n316L不锈钢内丹实测保温12小时\n",
        encoding="utf-8",
    )
    p_vtt = _run_py_isolated("transcript_kit.py", "parse", "--input", str(vtt_file))
    assert p_vtt.returncode == 0, p_vtt.stderr
    vtt_data = json.loads(p_vtt.stdout)
    assert vtt_data["segments"][0]["start"] == 1.0
    assert vtt_data["segments"][0]["text"] == "316L不锈钢内胆实测保温12小时"

    txt_file = tmp_path / "sample.txt"
    txt_file.write_text(
        "欢迎来到直播间。\n点下方小黄测领优汇券直接入手。\n",
        encoding="utf-8",
    )
    p_txt = _run_py_isolated("transcript_kit.py", "parse", "--input", str(txt_file))
    assert p_txt.returncode == 0, p_txt.stderr
    txt_data = json.loads(p_txt.stdout)
    assert len(txt_data["segments"]) == 2
    assert "小黄车" in txt_data["text"] and "优惠券" in txt_data["text"]


def test_end_to_end_pipeline_transcript_audit_and_export(tmp_path: Path) -> None:
    # Step 1: transcript_kit parse -> cleaned transcript.json
    cleaned_transcript = tmp_path / "transcript.json"
    p_tr = _run_py_isolated(
        "transcript_kit.py",
        "parse",
        "--input",
        str(DEMO_TRANSCRIPT),
        "--out",
        str(cleaned_transcript),
    )
    assert p_tr.returncode == 0, p_tr.stderr

    # Step 2: qianchuan_audit scan (--text and --file)
    p_scan_txt = _run_py_isolated(
        "qianchuan_audit.py",
        "scan",
        "--text",
        "今天全网最低99元，实测100%不伤发且永不褪色",
    )
    assert p_scan_txt.returncode == 0, p_scan_txt.stderr
    scan_txt = json.loads(p_scan_txt.stdout)
    assert scan_txt["total_prohibited_rules"] == 25
    assert {"全网最低", "100%", "永不褪色"} <= set(scan_txt["risk_words"])
    assert "源头直降" in scan_txt["cleaned_text"]
    assert "固色耐洗" in scan_txt["cleaned_text"]

    p_scan_file = _run_py_isolated("qianchuan_audit.py", "scan", "--file", str(cleaned_transcript))
    assert p_scan_file.returncode == 0, p_scan_file.stderr
    scan_file = json.loads(p_scan_file.stdout)
    assert {"全网最低", "100%", "永不褪色"} <= set(scan_file["risk_words"])
    assert scan_file["hit_items"] >= 3

    # Step 3: qianchuan_audit score on a 4-clip plan (1 bad greeting opener + 3 highlights)
    raw_plan = {
        "clips": [
            {
                "id": 1,
                "title": "开场寒暄报库存",
                "start": 0.0,
                "end": 15.0,
                "hook_text": "欢迎宝子们别拍了",
                "badge_text": "直播间福利",
                "cta_text": "点点关注",
                "selling_angle": "开场互动",
            },
            {
                "id": 2,
                "title": "316L随行杯12小时锁温防漏实测",
                "start": 16.0,
                "end": 58.0,
                "hook_text": "普通杯装咖啡发酸漏水？看316L实测",
                "badge_text": "316L母婴级内胆",
                "cta_text": "99元现货直发·7天无理由带运费险",
                "selling_angle": "316L内胆不串味+12小时锁温+一键弹盖倒扣防漏+99元源头直发",
            },
            {
                "id": 3,
                "title": "11万转高速吹风机3分半速干对比",
                "start": 68.0,
                "end": 114.0,
                "hook_text": "长发吹20分钟炸毛？11万转3分半吹干",
                "badge_text": "11万转+2亿负离子",
                "cta_text": "领券199元·2年质保+运费险",
                "selling_angle": "11万转无刷电机+340g轻巧+59dB低噪+2亿负离子护发+199元补贴",
            },
            {
                "id": 4,
                "title": "专柜239vs工厂99透明拆账双品组合",
                "start": 126.0,
                "end": 170.0,
                "hook_text": "为什么专柜239的316L杯这里只要99？",
                "badge_text": "检测报告可查·工厂直发",
                "cta_text": "点小黄车领券下单·7天无理由运费险",
                "selling_angle": "去中间商溢价+第三方检测报告+双品合单立减20元+无忧试测",
                "ad_titles": [
                    "为什么专柜239的316L保温杯源头直发只要99？",
                    "别再交品牌溢价！500ml316L随行杯实测12小时锁温",
                ],
            },
        ]
    }
    plan_in = tmp_path / "clips_plan.json"
    plan_in.write_text(json.dumps(raw_plan, ensure_ascii=False, indent=2), encoding="utf-8")

    scored_plan_path = tmp_path / "clips_plan_scored.json"
    p_score = _run_py_isolated(
        "qianchuan_audit.py",
        "score",
        "--plan",
        str(plan_in),
        "--transcript",
        str(cleaned_transcript),
        "--out",
        str(scored_plan_path),
    )
    assert p_score.returncode == 0, p_score.stderr
    scored = json.loads(scored_plan_path.read_text(encoding="utf-8"))
    clips = scored["clips"]
    assert len(clips) == 4
    for c in clips:
        assert 58 <= c["score"] <= 98
        assert set(c["score_dims"].keys()) == {"hook_3s", "proof", "human_feel", "cta_clarity"}
        assert c["stage_hint"]
        assert c["bottleneck"]
        assert isinstance(c["risk_words"], list)

    # Opener greeting clip must score significantly lower than highlight clips
    assert clips[0]["score"] < min(clips[1]["score"], clips[2]["score"], clips[3]["score"])
    assert "偏短" in clips[0]["stage_hint"]
    assert "30-50s 挂车直投" in clips[1]["stage_hint"]
    assert "永不褪色" in clips[1]["risk_words"]
    assert "100%" in clips[2]["risk_words"]
    assert "全网最低" in clips[3]["risk_words"]

    # Step 4: export_kit -> UTF-8-BOM CSV + per-clip .srt + render_plan.json
    out_dir = tmp_path / "export_out"
    p_exp = _run_py_isolated(
        "export_kit.py",
        "--plan",
        str(scored_plan_path),
        "--transcript",
        str(cleaned_transcript),
        "--out-dir",
        str(out_dir),
    )
    assert p_exp.returncode == 0, p_exp.stderr
    exp_res = json.loads(p_exp.stdout)

    csv_path = Path(exp_res["csv_path"])
    assert csv_path.name == "千川批量投放计划与标题表.csv"
    assert csv_path.read_bytes().startswith(b"\xef\xbb\xbf"), "CSV must have UTF-8 BOM for Excel"
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert len(rows) == 5  # header + 4 clips
    header = rows[0]
    for required_col in ("序号", "标题", "区间", "综合评分", "违禁词检查", "Hook大字", "角标", "底部CTA", "千川标题1", "千川标题5"):
        assert required_col in header
    # Verify 5 ad titles populated for every clip
    t1_idx = header.index("千川标题1")
    for data_row in rows[1:]:
        assert all(cell.strip() for cell in data_row[t1_idx : t1_idx + 5])

    # Verify SRTs exist and have valid zero-based SRT timestamps
    assert len(exp_res["srt_files"]) == 4
    for srt_str in exp_res["srt_files"]:
        srt_p = Path(srt_str)
        assert srt_p.is_file()
        srt_body = srt_p.read_text(encoding="utf-8")
        assert "00:00:00,000 -->" in srt_body

    # Verify render_plan.json validates cleanly against backend RenderPlanRequest schema
    render_plan_path = Path(exp_res["render_plan_path"])
    render_payload = json.loads(render_plan_path.read_text(encoding="utf-8"))
    assert render_payload["silence_cut"] is True
    assert len(render_payload["clips"]) == 4

    sys.path.insert(0, str(STUDIO_ROOT / "backend"))
    from main import RenderPlanRequest  # noqa: PLC0415

    validated = RenderPlanRequest.model_validate(render_payload)
    assert len(validated.clips) == 4
    assert validated.clips[1].start == 16.0
    assert validated.clips[1].end == 58.0


def test_qianchuan_audit_matches_backend_vision_scores() -> None:
    """Ensure extracted stdlib evaluator produces identical scores to backend/vision.py."""
    sys.path.insert(0, str(SCRIPTS_DIR))
    sys.path.insert(0, str(STUDIO_ROOT / "backend"))
    import qianchuan_audit as qa  # noqa: PLC0415
    import vision as backend_vision  # noqa: PLC0415

    assert qa.QIANCHUAN_PROHIBITED_WORDS == backend_vision.QIANCHUAN_PROHIBITED_WORDS

    kwargs = dict(
        duration_sec=42.0,
        title="316L随行杯实测对比",
        hook_text="为什么普通保温杯装咖啡发酸？看316L实测",
        selling_angle="316L内胆+12小时锁温+一键弹盖防漏",
        captions_text="现场实测98度开水12小时保温500ml容量，点下方小黄车99元带运费险7天无理由",
        risk_words=[],
        cta_text="点小黄车99元现货直发·运费险",
    )
    assert qa.evaluate_qianchuan_clip(**kwargs) == backend_vision.evaluate_qianchuan_clip(**kwargs)
