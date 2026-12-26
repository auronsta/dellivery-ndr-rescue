"""FastAPI application entry point serving all backend API routes for Dellivery NDR Rescue."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.agent.agent import Agent
from backend.config import config
from backend.db import (
    audit_pii,
    brand_config_for,
    compute_metrics,
    count_conversations,
    get_conversation,
    get_eval_run,
    get_last_messages,
    get_ndr,
    get_shipment,
    init_db,
    list_brand_configs,
    list_conversations,
    list_distinct_live_brands,
    list_eval_results,
    list_eval_runs,
    list_messages,
    list_ndrs_by_awb,
    list_timeline,
    list_writes,
    log_webhook,
    set_brand_config,
    tenant_scope,
    upsert_ndr,
    upsert_shipment_from_ndr,
)
from backend.eval.run import run_eval
from backend.jobs import job_state, start_jobs, stop_jobs
from backend.metrics import with_derived
from backend.security import (
    api_json,
    check_brand_access,
    check_inbound_rate_limit,
    error_response,
    require_ops_auth,
    sanitize_customer_message,
    sanitize_error_text,
    verify_chat_token,
    verify_mutation_csrf,
)
from backend.serialize import conversation_detail, conversation_summary
from backend.time_utils import now_iso

logging.basicConfig(level=getattr(logging, config.log_level.upper(), logging.INFO))

_agent_singleton: Agent | None = None
_eval_bg_tasks: set[asyncio.Task[Any]] = set()


def get_agent() -> Agent:
    global _agent_singleton
    if _agent_singleton is None:
        _agent_singleton = Agent(db_path=config.db_path)
    return _agent_singleton


def reset_agent() -> None:
    global _agent_singleton
    _agent_singleton = None


async def _parse_json_body(req: Request, *, allow_empty: bool = False) -> tuple[dict[str, Any] | None, Any]:
    raw = await req.body()
    if not raw or not raw.strip():
        if allow_empty:
            return {}, None
        return None, error_response("Invalid JSON body", 400)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except Exception:
        return None, error_response("Invalid JSON body", 400)
    if not isinstance(parsed, dict):
        return None, error_response("Invalid JSON body", 400)
    return parsed, None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(config.db_path)
    agent = get_agent()
    if not config.disable_background_jobs:
        start_jobs(agent)
    try:
        yield
    finally:
        await stop_jobs()


app = FastAPI(title="Dellivery NDR Rescue API", version="1.0.0", lifespan=lifespan)


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(_req: Request, exc: StarletteHTTPException):
    return error_response(str(exc.detail or "Request error"), exc.status_code)


@app.exception_handler(RequestValidationError)
async def _validation_exception_handler(_req: Request, exc: RequestValidationError):
    return error_response("Invalid request parameters", 400, {"details": exc.errors()})


# ---------------------------------------------------------------------------
# Health & Operational Metrics
# ---------------------------------------------------------------------------


@app.get("/api/health")
async def health():
    init_db(config.db_path)
    m = compute_metrics()
    js = job_state()
    return api_json(
        {
            "ok": True,
            "service": "dellivery-ndr-rescue",
            "conversations": m["total"],
            "contacted": m["contacted"],
            "rescued": m["rescued"],
            "jobs": {"lastPollAt": js["lastPollAt"], "ingested": js["ingested"]},
            "time": now_iso(),
        }
    )


@app.get("/api/metrics")
async def metrics(req: Request):
    if auth_err := require_ops_auth(req):
        return auth_err
    allowed = config.ops_allowed_brands or None
    return api_json(with_derived(compute_metrics(allowed_brands=allowed)))


# ---------------------------------------------------------------------------
# Operations Console Conversations & Actions
# ---------------------------------------------------------------------------


@app.get("/api/conversations")
async def get_conversations(req: Request):
    if auth_err := require_ops_auth(req):
        return auth_err
    sp = req.query_params
    req_brand = sp.get("brand") or None
    if req_brand:
        if brand_err := check_brand_access(req_brand):
            return brand_err
    allowed = config.ops_allowed_brands or None
    try:
        limit = min(200, int(sp.get("limit") or 100))
    except ValueError:
        limit = 100
    try:
        offset = max(0, int(sp.get("offset") or 0))
    except ValueError:
        offset = 0

    filters = {
        "status": sp.get("status") or None,
        "reason": sp.get("reason") or None,
        "brand": req_brand,
        "allowed_brands": allowed,
        "language": sp.get("language") or None,
        "outcome": sp.get("outcome") or None,
        "date": sp.get("date") or None,
        "q": sp.get("q") or None,
    }
    rows = list_conversations(**filters, limit=limit, offset=offset)
    last_map = get_last_messages([r["id"] for r in rows])
    m = compute_metrics(allowed_brands=allowed)
    return api_json(
        {
            "conversations": [conversation_summary(r, last_map.get(r["id"])) for r in rows],
            "total": count_conversations(**filters),
            "metrics": with_derived(m),
        }
    )


@app.get("/api/conversations/{conv_id}")
async def get_conversation_detail(req: Request, conv_id: str):
    for_customer = req.query_params.get("view") == "customer"
    if for_customer:
        if tok_err := verify_chat_token(req, conv_id):
            return tok_err
    else:
        if auth_err := require_ops_auth(req):
            return auth_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    if not for_customer:
        if brand_err := check_brand_access(conv.get("brand")):
            return brand_err
    tkh = conv.get("tenant_key_hash") or "default"
    return api_json(
        conversation_detail(
            conv,
            list_messages(conv_id),
            list_timeline(conv["awb"], tenant_key_hash=tkh),
            list_writes(conv["awb"], tenant_key_hash=tkh),
            get_shipment(conv["awb"], tenant_key_hash=tkh),
            for_customer=for_customer,
            attempts=list_ndrs_by_awb(conv["awb"], tenant_key_hash=tkh),
        )
    )


@app.post("/api/conversations/{conv_id}/messages")
async def post_ops_message(req: Request, conv_id: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    if brand_err := check_brand_access(conv.get("brand")):
        return brand_err

    body, err_res = await _parse_json_body(req)
    if err_res:
        return err_res
    text, clean_err = sanitize_customer_message((body or {}).get("text"))
    if clean_err:
        return clean_err
    try:
        sent = get_agent().ops_message(conv_id, text or "", (body or {}).get("agent") or config.demo_ops_name)
        return api_json({"message": {"id": sent["id"], "text": sent["text"], "at": sent["created_at"]}})
    except Exception as err:
        status = 404 if "not found" in str(err).lower() else 400
        return error_response(str(err), status)


@app.post("/api/conversations/{conv_id}/takeover")
async def post_takeover(req: Request, conv_id: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    if brand_err := check_brand_access(conv.get("brand")):
        return brand_err
    body, _ = await _parse_json_body(req, allow_empty=True)
    try:
        updated = get_agent().takeover(conv_id, (body or {}).get("agent") or config.demo_ops_name)
        return api_json({"conversation": updated})
    except Exception as err:
        status = 404 if "not found" in str(err).lower() else 400
        return error_response(str(err), status)


@app.post("/api/conversations/{conv_id}/release")
async def post_release(req: Request, conv_id: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    if brand_err := check_brand_access(conv.get("brand")):
        return brand_err
    try:
        updated = get_agent().release(conv_id, config.demo_ops_name)
        return api_json({"conversation": updated})
    except Exception as err:
        status = 404 if "not found" in str(err).lower() else 400
        return error_response(str(err), status)


@app.post("/api/conversations/{conv_id}/reveal")
async def post_reveal(req: Request, conv_id: str):
    if auth_err := require_ops_auth(req, strict=True):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    if brand_err := check_brand_access(conv.get("brand")):
        return brand_err
    shipment = get_shipment(conv["awb"])
    audit_pii(conversation_id=conv_id, actor="ops-desk", action="reveal_pii")
    return api_json(
        {
            "pii": (
                {
                    "name": shipment.get("customer_name"),
                    "phone": shipment.get("customer_phone"),
                    "address_line1": shipment.get("address_line1"),
                    "address_landmark": shipment.get("address_landmark"),
                    "address_city": shipment.get("address_city"),
                    "address_pincode": shipment.get("address_pincode"),
                }
                if shipment
                else None
            ),
            "audited": True,
        }
    )


@app.post("/api/conversations/{conv_id}/voice")
async def post_voice(req: Request, conv_id: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    if brand_err := check_brand_access(conv.get("brand")):
        return brand_err
    body, _ = await _parse_json_body(req, allow_empty=True)
    try:
        res = await get_agent().escalate_voice_call(conv_id, (body or {}).get("actor") or config.demo_ops_name)
        return api_json(res)
    except Exception as err:
        status = 404 if "not found" in str(err).lower() else 400
        return error_response(str(err) or "Could not queue voice escalation", status)


# ---------------------------------------------------------------------------
# Public Customer Chat Routes (decoupled from /api/eval/*)
# ---------------------------------------------------------------------------


@app.get("/api/c/{conv_id}")
async def get_customer_chat(req: Request, conv_id: str):
    if tok_err := verify_chat_token(req, conv_id):
        return tok_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    tkh = conv.get("tenant_key_hash") or "default"
    return api_json(
        conversation_detail(
            conv,
            list_messages(conv_id),
            list_timeline(conv["awb"], tenant_key_hash=tkh),
            list_writes(conv["awb"], tenant_key_hash=tkh),
            get_shipment(conv["awb"], tenant_key_hash=tkh),
            for_customer=True,
            attempts=list_ndrs_by_awb(conv["awb"], tenant_key_hash=tkh),
        )
    )


@app.post("/api/c/{conv_id}/messages")
async def post_customer_chat_message(req: Request, conv_id: str):
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    if tok_err := verify_chat_token(req, conv_id):
        return tok_err
    if rl_err := check_inbound_rate_limit(req, conv_id):
        return rl_err
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)

    body, err_res = await _parse_json_body(req)
    if err_res:
        return err_res
    text, clean_err = sanitize_customer_message((body or {}).get("text"))
    if clean_err:
        return clean_err
    try:
        result = await get_agent().handle_customer_message(conversation_id=conv_id, text=text or "")
        return api_json({"messages": result["messages"]})
    except Exception as err:
        status = 404 if "not found" in str(err).lower() else 500
        return error_response(str(err) or "Could not process message", status)


# ---------------------------------------------------------------------------
# Brand Settings (G2)
# ---------------------------------------------------------------------------


@app.get("/api/brands")
async def get_brands(req: Request):
    if auth_err := require_ops_auth(req):
        return auth_err
    configured = list_brand_configs()
    distinct = list_distinct_live_brands()
    names = list(dict.fromkeys([b["brand"] for b in configured] + distinct))
    if config.ops_allowed_brands:
        allow_set = {b.lower() for b in config.ops_allowed_brands}
        names = [n for n in names if n.lower() in allow_set]
    return api_json({"brands": [brand_config_for(n) for n in names]})


@app.put("/api/brands")
async def put_brands(req: Request):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    body, err_res = await _parse_json_body(req)
    if err_res:
        return err_res
    brand = str((body or {}).get("brand") or "").strip()
    if not brand:
        return error_response("brand is required", 400)
    if brand_err := check_brand_access(brand):
        return brand_err
    saved = set_brand_config(
        brand,
        tone=(body or {}).get("tone"),
        allowed_actions=(body or {}).get("allowed_actions"),
        languages=(body or {}).get("languages"),
        signature=(body or {}).get("signature"),
    )
    return api_json({"brand": saved})


@app.get("/api/brands/{brand}")
async def get_brand(req: Request, brand: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    decoded = unquote(brand)
    if brand_err := check_brand_access(decoded):
        return brand_err
    return api_json({"brand": brand_config_for(decoded)})


@app.put("/api/brands/{brand}")
async def put_brand(req: Request, brand: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    decoded = unquote(brand)
    if brand_err := check_brand_access(decoded):
        return brand_err
    body, err_res = await _parse_json_body(req)
    if err_res:
        return err_res
    saved = set_brand_config(
        decoded,
        tone=(body or {}).get("tone"),
        allowed_actions=(body or {}).get("allowed_actions"),
        languages=(body or {}).get("languages"),
        signature=(body or {}).get("signature"),
    )
    return api_json({"brand": saved})


# ---------------------------------------------------------------------------
# TMS Webhook Receiver
# ---------------------------------------------------------------------------


MAX_WEBHOOK_BYTES = 512 * 1024


@app.post("/api/webhooks/tms")
async def post_webhook_tms(req: Request):
    raw = await req.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        return api_json({"ok": False, "error": {"message": "Webhook payload too large"}}, status_code=413)
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
        if not isinstance(payload, dict):
            raise ValueError("object required")
    except Exception:
        return api_json({"ok": False, "error": {"message": "Invalid JSON body"}}, status_code=400)

    secret = req.headers.get("x-webhook-secret")
    if config.webhook_secret and secret != config.webhook_secret:
        return api_json({"ok": False, "error": {"message": "Unauthorized webhook secret"}}, status_code=401)

    logged = log_webhook(payload)
    if not logged["inserted"]:
        return api_json({"ok": True, "duplicate": True, "started": False})

    data_part = payload.get("data")
    ndr = None
    if isinstance(data_part, dict):
        ndr = data_part.get("ndr") or data_part
    if not isinstance(ndr, dict):
        ndr = payload.get("ndr")
    if not isinstance(ndr, dict) or not ndr.get("awb"):
        return api_json({"ok": True, "ignored": True, "reason": "no ndr payload"})

    if not ndr.get("ndr_id"):
        sig = f"{ndr['awb']}:{ndr.get('reason_code') or ''}:{ndr.get('attempted_at') or ''}"
        ndr["ndr_id"] = "wh_" + hashlib.sha256(sig.encode("utf-8")).hexdigest()[:16]

    tkh = tenant_scope(config.tms_api_key)
    existed = get_ndr(ndr["ndr_id"], tenant_key_hash=tkh) is not None
    upsert_shipment_from_ndr(ndr, tenant_key_hash=tkh)
    upsert_ndr(ndr, tenant_key_hash=tkh)
    if not existed and config.auto_start_new and config.tms_api_key:
        try:
            await get_agent().start_conversation(awb=ndr["awb"], tms_key=config.tms_api_key, ndr=ndr, source="webhook")
        except Exception as err:
            return api_json({"ok": True, "started": False, "error": sanitize_error_text(str(err))})
    return api_json({"ok": True, "started": (not existed and config.auto_start_new)})


# ---------------------------------------------------------------------------
# Eval Harness Runs (Console Analytics)
# ---------------------------------------------------------------------------


@app.get("/api/eval/runs")
async def get_eval_runs(req: Request):
    if auth_err := require_ops_auth(req):
        return auth_err
    return api_json({"runs": list_eval_runs(20)})


@app.post("/api/eval/runs")
async def post_eval_runs(req: Request):
    if auth_err := require_ops_auth(req):
        return auth_err
    if csrf_err := verify_mutation_csrf(req):
        return csrf_err
    body, _ = await _parse_json_body(req, allow_empty=True)
    b = body or {}
    try:
        limit = min(300, max(1, int(b.get("limit") if b.get("limit") is not None else 300)))
        concurrency = min(8, max(1, int(b.get("concurrency") if b.get("concurrency") is not None else 4)))
    except (TypeError, ValueError):
        return error_response("limit and concurrency must be integers", 400)
    running = next((r for r in list_eval_runs(5) if r.get("status") == "running"), None)
    if running:
        return error_response("An eval run is already in progress", 409, {"run_id": running["id"]})

    coro = run_eval(limit=limit, concurrency=concurrency, mode=config.llm_provider or "local")
    if b.get("sync"):
        report = await coro
        return api_json({"run": report})

    task = asyncio.create_task(coro)
    _eval_bg_tasks.add(task)
    task.add_done_callback(_eval_bg_tasks.discard)
    return api_json({"started": True, "limit": limit, "concurrency": concurrency}, status_code=202)


@app.get("/api/eval/runs/{run_id}")
async def get_eval_run_detail(req: Request, run_id: str):
    if auth_err := require_ops_auth(req):
        return auth_err
    run = get_eval_run(run_id)
    if not run:
        return error_response("Run not found", 404)
    results = list_eval_results(run_id)
    return api_json(
        {
            "run": run,
            "results": [
                {
                    "conversation_id": r["conversation_id"],
                    "reason_code": r.get("reason_code"),
                    "language": r.get("language"),
                    "gold_action": r["gold_action"],
                    "predicted_action": r.get("predicted_action"),
                    "correct": bool(r.get("correct")),
                    "detail": json.loads(r["detail"]) if r.get("detail") else None,
                }
                for r in results
            ],
        }
    )


# ---------------------------------------------------------------------------
# Mandatory Automated Evaluation Hooks (Exact Contracts Preserved)
# ---------------------------------------------------------------------------


@app.post("/api/eval/conversations")
async def eval_start_conversation(req: Request):
    if not config.eval_hooks_enabled:
        return error_response("Eval hooks are disabled on this deployment", 404)
    body, err_res = await _parse_json_body(req)
    if err_res:
        return err_res
    raw_awb = (body or {}).get("awb")
    raw_key = (body or {}).get("tms_api_key")
    if not isinstance(raw_awb, str) or not isinstance(raw_key, str):
        return error_response("awb and tms_api_key must be strings", 400)
    if any(ord(c) < 32 or ord(c) == 127 for c in raw_awb):
        return error_response("awb contains invalid control characters", 400)
    awb = raw_awb.strip()
    tms_api_key = raw_key.strip()
    if not awb or not tms_api_key:
        return error_response("awb and tms_api_key are required", 400)
    if len(awb) > 128 or len(tms_api_key) > 512 or ".." in awb or "/" in awb or "\\" in awb:
        return error_response("Invalid awb or tms_api_key format", 400)
    try:
        res = await get_agent().start_conversation(awb=awb, tms_key=tms_api_key, source="eval")
        conv = res.get("conversation")
        if not conv:
            return error_response("Conversation could not be started (shipment opted out)", 409)
        return api_json({"conversation_id": conv["id"], "messages": res["messages"]})
    except Exception as err:
        upstream_status = getattr(err, "status", 0)
        safe_msg = sanitize_error_text(str(err))
        if upstream_status in (401, 403):
            return error_response(safe_msg or "Invalid TMS credentials", 401)
        if upstream_status == 404 or "no ndr found" in str(err).lower():
            return error_response(safe_msg or "Shipment or NDR not found", 404)
        return error_response("Could not start conversation", 502)


@app.post("/api/eval/conversations/{conv_id}/messages")
async def eval_customer_message(req: Request, conv_id: str):
    if not config.eval_hooks_enabled:
        return error_response("Eval hooks are disabled on this deployment", 404)
    conv = get_conversation(conv_id)
    if not conv:
        return error_response("Conversation not found", 404)
    body, err_res = await _parse_json_body(req)
    if err_res:
        return err_res
    text, clean_err = sanitize_customer_message((body or {}).get("text"))
    if clean_err:
        return clean_err
    try:
        res = await get_agent().handle_customer_message(conversation_id=conv_id, text=text or "")
        return api_json({"messages": res["messages"]})
    except Exception as err:
        status = 404 if "not found" in str(err).lower() else 500
        return error_response(str(err) or "Could not process message", status)
