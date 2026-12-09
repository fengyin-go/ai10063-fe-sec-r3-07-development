"""模板发布席 HTTP 接口：模板保真、单份许可回放、例外凭据生命周期、
候选冻结/部分批准/全量发布、旧版本、样本与证据。

所有业务判断都在 ``app.publishing.store`` / ``policy`` 中，本层只做协议转换。
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response

from app.publishing.corpus import CORPUS_HTML, corpus_sha256
from app.publishing.policy import PROFILES
from app.publishing.store import EVIDENCE_DIR, publish_store

router = APIRouter(prefix="/api/publish", tags=["模板发布席"])
alias_router = APIRouter(prefix="/api", tags=["发布席别名"])


async def _json(request: Request) -> dict[str, Any]:
    if request.headers.get("content-length") == "0" or not request.headers.get("content-type"):
        return {}
    try:
        return await request.json()
    except Exception:
        return {}


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'"))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------- 元信息
@router.get("/health")
def publish_health() -> dict[str, Any]:
    return {"ok": True, "scenario": "S11-template-publish", "evidence_dir": str(EVIDENCE_DIR)}


@router.get("/state")
def full_state() -> dict[str, Any]:
    return publish_store.state_view()


@router.post("/reset")
def reset_scenario() -> dict[str, Any]:
    return {"ok": True, "state": publish_store.reset(), "message": "已重置为 S11 初始冲突现场"}


@router.post("/scenario/conflict-demo")
def conflict_demo() -> dict[str, Any]:
    return publish_store.conflict_demo()


@router.get("/corpus")
def fixed_corpus() -> dict[str, Any]:
    state = publish_store.snapshot()
    return {
        "id": state["corpus"]["id"],
        "text": CORPUS_HTML,
        "sha256": corpus_sha256(),
        "constructs": state["corpus"]["constructs"],
    }


@router.get("/profiles")
def rule_profiles() -> list[dict[str, str]]:
    return PROFILES


# ---------------------------------------------------------------- 模板管理
@router.get("/templates")
def list_templates() -> dict[str, Any]:
    return {"items": publish_store.list_templates(), "total": len(publish_store.list_templates())}


@router.get("/templates/{tid}")
def get_template(tid: str) -> dict[str, Any]:
    try:
        return publish_store.get_template(tid)
    except (KeyError, ValueError) as exc:
        raise _error(exc)


@router.post("/templates/{tid}/save")
async def save_template(tid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    body = payload.get("body", payload.get("text"))
    if body is None:
        raise HTTPException(status_code=422, detail="缺少 body（模板原文）")
    try:
        tpl = publish_store.save_template(
            tid, str(body), actor=str(payload.get("actor") or "admin"), note=payload.get("note")
        )
        return {"ok": True, "message": "模板原文已保存，标记按原文保留", "template": tpl,
                "body_sha256": tpl["body_sha256"]}
    except (KeyError, ValueError) as exc:
        raise _error(exc)


@router.get("/templates/{tid}/reopen")
def reopen_template(tid: str) -> dict[str, Any]:
    try:
        return publish_store.reopen_template(tid)
    except KeyError as exc:
        raise _error(exc)


@router.get("/templates/{tid}/export")
def export_template(tid: str, format: str = "html") -> Response:
    try:
        tpl = publish_store.get_template(tid)
    except KeyError as exc:
        raise _error(exc)
    if format == "txt":
        media = "text/plain; charset=utf-8"
        filename = f"{tid}.txt"
    else:
        media = "text/html; charset=utf-8"
        filename = f"{tid}.html"
    return Response(
        content=tpl["body"],
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "X-Body-Sha256": tpl["body_sha256"]},
    )


@router.post("/templates/{tid}/check")
async def replay_template_check(tid: str, request: Request) -> dict[str, Any]:
    """发布席核心动作：按**该模板自己绑定的许可 + 作用于该模板的有效例外凭据**回放。"""
    payload = await _json(request)
    profile = str(payload.get("profile") or "full")
    actor = str(payload.get("actor") or "desk")
    try:
        report = publish_store.check_template(tid, profile, actor=actor)
        return {"ok": report["verdict"] == "pass", "report": report,
                "message": "回放通过：当前许可覆盖全部标记" if report["verdict"] == "pass"
                else f"回放拦截：{len(report['violations'])} 项未被当前许可覆盖"}
    except KeyError as exc:
        raise _error(exc)


# 无模板上下文的策略试算（供回归交叉比对）
@router.post("/policy/check")
async def policy_check(request: Request) -> dict[str, Any]:
    payload = await _json(request)
    tid = payload.get("template_id")
    profile = str(payload.get("profile") or "full")
    source = payload.get("body")
    if tid:
        try:
            report = publish_store.evaluate(tid, profile, source=source)
            return {"ok": report["verdict"] == "pass", "report": report}
        except KeyError as exc:
            raise _error(exc)
    raise HTTPException(status_code=422, detail="需要 template_id")


# ---------------------------------------------------------------- 许可 / 审核人 / 凭据
@router.get("/licenses")
def list_licenses() -> dict[str, Any]:
    return {"items": publish_store.snapshot()["licenses"]}


@router.get("/reviewers")
def list_reviewers() -> dict[str, Any]:
    return {"items": publish_store.list_reviewers()}


@router.post("/reviewers/{rid}/revoke")
async def revoke_reviewer(rid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        result = publish_store.revoke_reviewer(
            rid, actor=str(payload.get("actor") or "admin"),
            reason=str(payload.get("reason") or "权限撤销"),
        )
        return {"ok": True, **result}
    except KeyError as exc:
        raise _error(exc)


@router.get("/grants")
def list_grants() -> dict[str, Any]:
    return {"items": publish_store.list_grants()}


@router.post("/grants")
async def issue_grant(request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        grant = publish_store.issue_grant(
            template_id=str(payload["template_id"]),
            reviewer_id=str(payload["reviewer_id"]),
            actor=payload.get("actor"),
            scope=payload.get("scope"),
            note=payload.get("note"),
            activate=bool(payload.get("activate", True)),
        )
        return {"ok": True, "grant": grant, "message": f"例外凭据 {grant['credential']} 已签发"}
    except (KeyError, PermissionError, ValueError) as exc:
        raise _error(exc)


@router.post("/grants/reissue")
async def reissue_grant(request: Request) -> dict[str, Any]:
    """新审核人重发例外的语义化入口。"""
    payload = await _json(request)
    payload.setdefault("reviewer_id", "rev-new")
    payload.setdefault("template_id", "tpl-same-exc")
    return await issue_grant(request)


@router.post("/grants/{gid}/approve")
async def approve_grant(gid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        grant = publish_store.approve_grant(gid, actor=str(payload.get("actor") or "admin"))
        return {"ok": True, "grant": grant}
    except (KeyError, PermissionError) as exc:
        raise _error(exc)


@router.post("/grants/{gid}/revoke")
async def revoke_grant(gid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        grant = publish_store.revoke_grant(gid, actor=str(payload.get("actor") or "admin"),
                                           reason=str(payload.get("reason") or "凭据撤销"))
        return {"ok": True, "grant": grant}
    except KeyError as exc:
        raise _error(exc)


# ---------------------------------------------------------------- 候选发布
@router.get("/candidates")
def list_candidates() -> dict[str, Any]:
    return {"items": publish_store.list_candidates()}


@router.post("/candidates")
async def create_candidate(request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        cand = publish_store.create_candidate(
            str(payload["template_id"]), title=payload.get("title"),
            actor=str(payload.get("actor") or "admin"),
        )
        return {"ok": True, "candidate": cand}
    except KeyError as exc:
        raise _error(exc)


@router.get("/candidates/{cid}")
def get_candidate(cid: str) -> dict[str, Any]:
    try:
        return publish_store.get_candidate(cid)
    except KeyError as exc:
        raise _error(exc)


@router.post("/candidates/{cid}/check")
async def candidate_check(cid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    profile = str(payload.get("profile") or "full")
    try:
        report = publish_store.candidate_check(cid, profile, actor=str(payload.get("actor") or "desk"))
        return {"ok": report["verdict"] == "pass", "report": report}
    except KeyError as exc:
        raise _error(exc)


@router.post("/candidates/{cid}/freeze")
async def freeze_candidate(cid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        cand = publish_store.freeze_candidate(cid, actor=str(payload.get("actor") or "admin"),
                                              reason=payload.get("reason"))
        return {"ok": True, "candidate": cand, "message": "候选已冻结，当前快照锁定等待确认"}
    except (KeyError, ValueError) as exc:
        raise _error(exc)


@router.post("/candidates/{cid}/resume")
async def resume_candidate(cid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        cand = publish_store.resume_candidate(cid, actor=str(payload.get("actor") or "admin"))
        return {"ok": True, "candidate": cand}
    except (KeyError, ValueError) as exc:
        raise _error(exc)


@router.post("/candidates/{cid}/approve-partial")
async def approve_partial(cid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        return publish_store.approve_partial(cid, actor=str(payload.get("actor") or "admin"))
    except (KeyError, ValueError) as exc:
        raise _error(exc)


@router.post("/candidates/{cid}/approve")
async def approve_full(cid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        return publish_store.approve_full(cid, actor=str(payload.get("actor") or "admin"))
    except KeyError as exc:
        raise _error(exc)


@router.post("/candidates/{cid}/publish")
async def publish_candidate(cid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        return publish_store.publish_candidate(cid, actor=str(payload.get("actor") or "admin"))
    except (KeyError, ValueError) as exc:
        raise _error(exc)


# ---------------------------------------------------------------- 发布版本
@router.get("/releases")
def list_releases() -> dict[str, Any]:
    return {"items": publish_store.snapshot()["releases"]}


@router.get("/releases/{rid}")
def get_release(rid: str) -> dict[str, Any]:
    try:
        return publish_store._release(rid)  # noqa: SLF001
    except KeyError as exc:
        raise _error(exc)


@router.get("/releases/{rid}/export")
def export_release(rid: str, format: str = "html") -> Response:
    try:
        rel = publish_store._release(rid)  # noqa: SLF001
    except KeyError as exc:
        raise _error(exc)
    media = "text/plain; charset=utf-8" if format == "txt" else "text/html; charset=utf-8"
    ext = "txt" if format == "txt" else "html"
    return Response(
        content=rel["body"],
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{rid}-{rel.get("version", "v")}.{ext}"',
                 "X-Release-Id": rid, "X-Availability": rel.get("availability", "available")},
    )


@router.post("/releases/{rid}/rollback")
async def rollback_release(rid: str, request: Request) -> dict[str, Any]:
    payload = await _json(request)
    try:
        return publish_store.rollback_release(rid, actor=str(payload.get("actor") or "admin"))
    except KeyError as exc:
        raise _error(exc)


# ---------------------------------------------------------------- 样本 / 证据 / 日志
@router.get("/samples")
def list_samples(only_reusable: bool = False) -> dict[str, Any]:
    return {"items": publish_store.list_samples(only_reusable=only_reusable)}


@router.post("/samples/register")
async def register_samples(request: Request) -> dict[str, Any]:
    payload = await _json(request)
    samples = payload.get("samples") if isinstance(payload, dict) else payload
    if not isinstance(samples, list):
        raise HTTPException(status_code=422, detail="需要 samples 数组")
    saved = publish_store.register_samples(samples)
    return {"ok": True, "registered": saved, "items": publish_store.list_samples()}


@router.get("/evidence")
def evidence_index() -> dict[str, Any]:
    return {"items": publish_store.evidence_index(), "dir": str(EVIDENCE_DIR)}


@router.get("/evidence/{key}")
def read_evidence(key: str) -> Any:
    try:
        return publish_store.read_evidence(key if key.endswith(".json") else f"{key}.json")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail=f"证据不存在：{key}（请先运行浏览器回归生成）")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/evidence-file/{name}")
def evidence_file(name: str) -> FileResponse:
    try:
        path = publish_store.evidence_file_path(name)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="证据文件不存在")
    return FileResponse(path, media_type="application/json; charset=utf-8", filename=name)


@router.get("/request-log")
def request_log(limit: int = 200) -> dict[str, Any]:
    return {"items": publish_store.read_request_log(limit)}


# ---------------------------------------------------------------- 别名（便于按领域命名直接访问）
@alias_router.get("/templates")
def alias_templates() -> dict[str, Any]:
    return list_templates()


@alias_router.get("/templates/{tid}")
def alias_template(tid: str) -> dict[str, Any]:
    return get_template(tid)


@alias_router.get("/templates/{tid}/export")
def alias_template_export(tid: str, format: str = "html") -> Response:
    return export_template(tid, format)
