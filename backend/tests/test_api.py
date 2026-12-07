"""Isolated unit tests for LiveClip Studio 2.0 backend (zero pollution of production DB or media)."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db as db_mod  # noqa: E402
import main as main_mod  # noqa: E402
import seed as seed_mod  # noqa: E402
from db import get_conn, init_db, normalize_captions  # noqa: E402
from main import app  # noqa: E402
from seed import run_seed  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    test_db = tmp_path / "test_liveclip.db"
    test_media = tmp_path / "media"
    test_clips = test_media / "clips"
    test_anchors = test_media / "anchors"
    test_clips.mkdir(parents=True, exist_ok=True)
    test_anchors.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db_mod, "DB_PATH", test_db)
    monkeypatch.setattr(seed_mod, "MEDIA_DIR", test_media)
    monkeypatch.setattr(seed_mod, "CLIPS_DIR", test_clips)
    monkeypatch.setattr(seed_mod, "ANCHORS_DIR", test_anchors)

    init_db()
    run_seed()


def test_health_and_404() -> None:
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

        r404 = client.get("/api/nonexistent_endpoint")
        assert r404.status_code == 404


def test_media_range_206() -> None:
    test_file = seed_mod.MEDIA_DIR / "_test_range.bin"
    test_file.write_bytes(b"0123456789ABCDEF")
    with TestClient(app) as client:
        r = client.get("/media/_test_range.bin", headers={"Range": "bytes=0-3"})
        assert r.status_code == 206
        assert r.content == b"0123"
        assert r.headers["content-range"] == "bytes 0-3/16"
        assert r.headers["accept-ranges"] == "bytes"


def test_anchors_and_ledger_contract() -> None:
    with TestClient(app) as client:
        r1 = client.get("/api/anchors")
        assert r1.status_code == 200
        anchors = r1.json()["anchors"]
        assert len(anchors) >= 1
        assert "bg_preview_url" in anchors[0]

        r2 = client.get("/api/ledger")
        assert r2.status_code == 200
        ledger = r2.json()
        assert ledger["unit"] == "Token"
        assert ledger["balance"] == 1000
        assert len(ledger["records"]) == 1


def test_caption_normalizer_rebuilds_tokens() -> None:
    raw = [{"text": "我家的是250克小山羊绒", "startFrame": 30, "endFrame": 90}]
    norm = normalize_captions(raw, fps=30)
    assert len(norm) == 1
    c = norm[0]
    assert c["start_sec"] == 1.0
    assert c["end_sec"] == 3.0
    assert any(t["highlight"] for t in c["tokens"])
    assert "".join(t["text"] for t in c["tokens"]) == "我家的是250克小山羊绒"


def test_rerender_and_fission_async_mocked() -> None:
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, created_at)
        VALUES ('s_unit', '单测场次', '/media/unit.mp4', 15.0, 'completed', '', '2026-11-24T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO clips (
            id, session_id, title, video_url, poster_url, props_path,
            duration_sec, start_sec, end_sec, score, selling_angle,
            hook_text, badge_text, cta_text, vision_mode,
            risk_words_json, captions_json, status, parent_clip_id, updated_at, created_at
        ) VALUES (
            'clip_unit', 's_unit', '单测切片', '/media/clips/clip_unit.mp4', '/media/clips/clip_unit.jpg', '',
            15.0, 2.0, 17.0, 91, '面料实证',
            '原Hook', '原角标', '原CTA', 'single_face_ready',
            '[]', '[{"text":"原字幕","startFrame":0,"endFrame":30}]', 'completed', NULL, 0, '2026-11-24T00:00:00Z'
        )
        """
    )
    conn.commit()
    conn.close()

    with (
        patch.object(main_mod, "_invoke_remotion_render", return_value=None),
        patch.object(
            main_mod,
            "generate_fission_hooks",
            new=AsyncMock(
                return_value=[
                    {"hook_text": "H1", "badge_text": "B1", "cta_text": "C1"},
                    {"hook_text": "H2", "badge_text": "B2", "cta_text": "C2"},
                    {"hook_text": "H3", "badge_text": "B3", "cta_text": "C3"},
                ]
            ),
        ),
        TestClient(app) as client,
    ):
        r = client.post(
            "/api/clips/clip_unit/rerender",
            json={
                "hook_text": "新Hook",
                "badge_text": "新角标",
                "captions": [{"text": "改后250克小山羊绒", "startFrame": 0, "endFrame": 45}],
            },
        )
        assert r.status_code == 200
        assert r.json()["hook_text"] == "新Hook"

        rf = client.post("/api/clips/clip_unit/fission", json={"count": 3})
        assert rf.status_code == 200
        assert len(rf.json()["children"]) == 3

        # Let background tasks finish inside TestClient event loop
        for _ in range(20):
            clips = client.get("/api/sessions/s_unit/clips").json()["clips"]
            if all(c["status"] == "completed" for c in clips):
                break
            time.sleep(0.05)

        clips = client.get("/api/sessions/s_unit/clips").json()["clips"]
        assert all(c["status"] == "completed" for c in clips)
        unit_clip = next(c for c in clips if c["id"] == "clip_unit")
        assert "?v=" in unit_clip["video_url"]
        assert unit_clip["captions"][0]["start_sec"] == 0.0

        ledger = client.get("/api/ledger").json()
        assert ledger["balance"] == 1000 - 10 - 30


def test_products_rooms_lexicon_and_exports() -> None:
    with TestClient(app) as client:
        # Products CRUD
        prods = client.get("/api/products").json()["products"]
        assert len(prods) >= 2
        created_p = client.post(
            "/api/products",
            json={"spu_code": "SPU-NEW", "name": "新品羊绒大衣", "price_rmb": 1299, "category": "大衣", "selling_points": "双面呢"},
        ).json()
        assert created_p["spu_code"] == "SPU-NEW"

        # Rooms CRUD
        rooms = client.get("/api/rooms").json()["rooms"]
        assert len(rooms) >= 1

        # Lexicon CRUD
        lex = client.post(
            "/api/lexicon",
            json={"kind": "typo", "source_term": "羊绒山", "target_term": "羊绒衫"},
        ).json()
        assert lex["source_term"] == "羊绒山"
        assert client.delete(f"/api/lexicon/{lex['id']}").status_code == 200

        # Seed a clip in basket and test Qianchuan ZIP + Jianying Draft ZIP export
        conn = get_conn()
        conn.execute(
            "INSERT INTO sessions (id, title, source_url, duration_sec, status, created_at) VALUES ('s_exp', '导出测试', '/media/e.mp4', 20.0, 'completed', '2026-11-24T00:00:00Z')"
        )
        conn.execute(
            """
            INSERT INTO clips (
                id, session_id, title, video_url, poster_url, props_path,
                duration_sec, start_sec, end_sec, score, selling_angle,
                hook_text, badge_text, cta_text, vision_mode,
                risk_words_json, captions_json, status, parent_clip_id,
                review_status, product_id, ad_titles_json, variant_style, updated_at, created_at
            ) VALUES (
                'clip_exp', 's_exp', '测试导出切片', '/media/clips/clip_exp.mp4', '/media/clips/clip_exp.jpg', '',
                20.0, 0.0, 20.0, 95, '面料实证',
                '测试Hook', '角标', 'CTA', 'single_face_ready',
                '[]', '[{"text":"测试字幕","startFrame":0,"endFrame":30}]', 'completed', NULL,
                'basket', 'prod_cashmere', '["标题1","标题2"]', 'gold', 0, '2026-11-24T00:00:00Z'
            )
            """
        )
        conn.commit()
        conn.close()
        (seed_mod.CLIPS_DIR / "clip_exp.mp4").write_bytes(b"FAKE_MP4")

        pack = client.post("/api/publish/qianchuan-pack", json={"batch_name": "单测包", "clip_ids": ["clip_exp"]})
        assert pack.status_code == 200
        zip_url = pack.json()["zip_url"]
        assert client.get(zip_url).status_code == 200

        jy = client.post("/api/clips/clip_exp/jianying-draft")
        assert jy.status_code == 200
        assert client.get(jy.json()["zip_url"]).status_code == 200


def test_douyin_url_normalizer() -> None:
    import asyncio
    from live_recorder import resolve_douyin_url

    search_url = "https://www.douyin.com/search/%E7%9B%B4%E6%92%AD?aid=d0a4&live_web_rid=255454322657&type=general"
    assert asyncio.run(resolve_douyin_url(search_url)) == "https://live.douyin.com/255454322657"
    assert asyncio.run(resolve_douyin_url("255454322657")) == "https://live.douyin.com/255454322657"
    assert asyncio.run(resolve_douyin_url("看直播 https://live.douyin.com/255454322657 快点进来")) == "https://live.douyin.com/255454322657"


def test_delete_and_batch_operations() -> None:
    conn = get_conn()
    conn.execute(
        "INSERT INTO sessions (id, title, source_url, duration_sec, status, created_at) VALUES ('s_del', '删除测试', '/media/d.mp4', 30.0, 'completed', '2026-11-24T00:00:00Z')"
    )
    for cid in ("c_del1", "c_del2", "c_del3"):
        conn.execute(
            """
            INSERT INTO clips (
                id, session_id, title, video_url, poster_url, props_path,
                duration_sec, start_sec, end_sec, score, selling_angle,
                hook_text, badge_text, cta_text, vision_mode,
                risk_words_json, captions_json, status, parent_clip_id,
                review_status, product_id, ad_titles_json, variant_style, updated_at, created_at
            ) VALUES (
                ?, 's_del', '删除测试片', ?, ?, '',
                35.0, 0.0, 35.0, 90, '测试',
                'H', 'B', 'C', 'single_face_ready',
                '[]', '[]', 'completed', NULL,
                'pending', 'prod_cashmere', '[]', 'gold', 0, '2026-11-24T00:00:00Z'
            )
            """,
            (cid, f"/media/clips/{cid}.mp4", f"/media/clips/{cid}.jpg"),
        )
        (seed_mod.CLIPS_DIR / f"{cid}.mp4").write_bytes(b"FAKE")
    conn.commit()
    conn.close()

    with TestClient(app) as client:
        r_bs = client.post("/api/clips/batch-status", json={"clip_ids": ["c_del1", "c_del2"], "review_status": "basket"})
        assert r_bs.status_code == 200
        assert r_bs.json()["updated"] == 2

        r_d1 = client.delete("/api/clips/c_del1")
        assert r_d1.status_code == 200
        assert r_d1.json()["status"] == "trashed"
        assert (seed_mod.CLIPS_DIR / "c_del1.mp4").exists()

        # Restore c_del1
        r_res = client.post("/api/clips/restore", json={"previous_statuses": r_d1.json()["previous_statuses"]})
        assert r_res.status_code == 200
        assert r_res.json()["restored"] == 1

        # Purge c_del1 permanently
        r_p1 = client.delete("/api/clips/c_del1/purge")
        assert r_p1.status_code == 200
        assert not (seed_mod.CLIPS_DIR / "c_del1.mp4").exists()

        r_bd = client.post("/api/clips/batch-delete", json={"clip_ids": ["c_del2"]})
        assert r_bd.status_code == 200
        assert r_bd.json()["deleted"] == 1
        assert (seed_mod.CLIPS_DIR / "c_del2.mp4").exists()

        r_empty = client.post("/api/clips/empty-trash")
        assert r_empty.status_code == 200
        assert r_empty.json()["purged"] == 1
        assert not (seed_mod.CLIPS_DIR / "c_del2.mp4").exists()

        r_ds = client.delete("/api/sessions/s_del")
        assert r_ds.status_code == 200
        assert not (seed_mod.CLIPS_DIR / "c_del3.mp4").exists()


def test_advisor_and_smart_defaults() -> None:
    conn = get_conn()
    conn.execute(
        "INSERT INTO sessions (id, title, source_url, duration_sec, status, created_at) VALUES ('s_adv', '顾问测试', '/media/a.mp4', 40.0, 'completed', '2026-11-24T00:00:00Z')"
    )
    conn.execute(
        """
        INSERT INTO clips (
            id, session_id, title, video_url, poster_url, props_path,
            duration_sec, start_sec, end_sec, score, selling_angle,
            hook_text, badge_text, cta_text, vision_mode,
            risk_words_json, captions_json, status, parent_clip_id,
            review_status, product_id, ad_titles_json, variant_style, updated_at, created_at
        ) VALUES (
            'c_adv1', 's_adv', '羊绒实拍', '/media/clips/c_adv1.mp4', '/media/clips/c_adv1.jpg', '',
            36.0, 0.0, 36.0, 92, '面料实证',
            '原Hook', '原角标', '原CTA', 'single_face_ready',
            '[]', '[{"text":"250克小山羊绒不扎皮肤","startFrame":0,"endFrame":30}]', 'completed', NULL,
            'pending', 'prod_cashmere', '[]', 'gold', 0, '2026-11-24T00:00:00Z'
        )
        """
    )
    conn.commit()
    conn.close()

    with (
        patch.object(
            main_mod,
            "polish_clip_copy",
            new=AsyncMock(
                return_value={
                    "hook_text": "250克小山羊绒贴身穿不扎",
                    "badge_text": "14.3μm 小山羊绒",
                    "cta_text": "现货直发 · 7天无理由",
                    "reason": "突出克重与不扎皮肤痛点",
                    "model": "group/deep-v4.1f",
                }
            ),
        ),
        TestClient(app) as client,
    ):
        r = client.post("/api/advisor/polish-clip", json={"clip_id": "c_adv1", "angle": "pain"})
        assert r.status_code == 200
        assert r.json()["hook_text"] == "250克小山羊绒贴身穿不扎"

        # Smart batch-basket
        rb = client.post("/api/clips/batch-basket", json={"session_id": "s_adv"})
        assert rb.status_code == 200
        assert rb.json()["updated"] == 1
        assert "c_adv1" in rb.json()["previous_statuses"]

        # Smart product creation without spu_code
        rp = client.post("/api/products", json={"name": "新品羊绒开衫", "price_rmb": 799})
        assert rp.status_code == 200
        assert rp.json()["spu_code"].startswith("款")


def test_qianchuan_scorer_differentiates_quality() -> None:
    from vision import compute_qianchuan_score

    hero_score = compute_qianchuan_score(
        40.1,
        "油污泼溅实测新型面料",
        "酱油红油直接泼",
        "用火锅油、酱油真实泼溅演示防污面料",
        "防污不沾油",
        [],
    )
    junk_score = compute_qianchuan_score(
        12.4,
        "粉色3000件售罄",
        "粉色别拍了",
        "只剩几百件断码催单",
        "粉色卖光了",
        [],
    )
    assert hero_score - junk_score >= 20


def test_qianchuan_4d_evaluation() -> None:
    from vision import evaluate_qianchuan_clip, scan_risk_words, sanitize_risk_words

    good = evaluate_qianchuan_clip(
        duration_sec=38.5,
        title="250克小山羊绒专柜对比实测",
        hook_text="专柜2千多，为什么我们敢卖699？",
        selling_angle="专柜比价+250g山羊绒实测不扎",
        captions_text="今天实测250g小山羊绒，贴身穿不扎，显瘦版型现货直发，下方小黄车领补贴。",
        risk_words=[],
        cta_text="下方小黄车领补贴 · 运费险",
        vision_mode="single_face_ready",
    )
    assert good["score"] >= 86
    assert good["hook_3s"] >= 8
    assert good["proof"] >= 8
    assert good["human_feel"] >= 8
    assert good["cta_clarity"] >= 8
    assert good["stage_hint"] == "30-50s 挂车直投"

    bad_text = "史上最低价，这件毛衣永不起球，粉色别拍了只剩几百件"
    bad_risks = scan_risk_words(bad_text)
    assert "史上最低" in bad_risks
    assert "永不起球" in bad_risks
    assert "史上最低" not in sanitize_risk_words(bad_text)

    bad = evaluate_qianchuan_clip(
        duration_sec=13.0,
        title="粉色断码催单",
        hook_text="粉色别拍了",
        selling_angle="催单",
        captions_text=bad_text,
        risk_words=bad_risks,
        cta_text="",
        vision_mode="blocked",
    )
    assert bad["score"] <= 68
    assert "违禁词" in bad["bottleneck"]


def test_rerender_updates_score_detail() -> None:
    conn = get_conn()
    conn.execute(
        """
        INSERT INTO sessions (id, title, source_url, duration_sec, status, progress_msg, created_at)
        VALUES ('s_sd', '诊断单测场次', '/media/sd.mp4', 40.0, 'completed', '', '2026-12-01T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO clips (
            id, session_id, title, video_url, poster_url, props_path,
            duration_sec, start_sec, end_sec, score, selling_angle,
            hook_text, badge_text, cta_text, vision_mode,
            risk_words_json, captions_json, status, parent_clip_id, updated_at, created_at
        ) VALUES (
            'clip_sd', 's_sd', '羊绒上身对比', '/media/clips/clip_sd.mp4', '/media/clips/clip_sd.jpg', '',
            36.0, 2.0, 38.0, 72, '痛点对比',
            '看看这件', '女装', '', 'single_face_ready',
            '[]', '[{"text":"上身看看","startFrame":0,"endFrame":45}]', 'completed', NULL, 0, '2026-12-01T00:00:00Z'
        )
        """
    )
    conn.commit()
    conn.close()

    with (
        patch.object(main_mod, "_invoke_remotion_render", return_value=None),
        TestClient(app) as client,
    ):
        r = client.post(
            "/api/clips/clip_sd/rerender",
            json={
                "hook_text": "为什么250g山羊绒单穿不扎？",
                "badge_text": "250g实测不扎",
                "cta_text": "点击下方小黄车领补贴 · 运费险",
                "captions": [
                    {"text": "今天实测250g山羊绒面料对比，显瘦不臃肿", "startFrame": 0, "endFrame": 60},
                    {"text": "现货直发支持7天无理由，点击下方小黄车下单", "startFrame": 60, "endFrame": 120},
                ],
                "mirror_horizontal": False,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["score"] >= 86
        sd = body["score_detail"]
        assert sd is not None
        assert sd["hook_3s"] >= 8
        assert sd["proof"] >= 8
        assert sd["cta_clarity"] >= 8
        assert sd["stage_hint"] == "30-50s 挂车直投"
