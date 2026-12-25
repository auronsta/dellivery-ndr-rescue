"""Live TMS Sandbox (M2) verification script in Python."""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import config
from backend.db import init_db, reset_db_handle
from backend.time_utils import ist_ymd, valid_reattempt_dates
from backend.tms.client import TmsClient, TmsError
from backend.tms.write_service import execute_write


async def main() -> None:
    tmp = tempfile.mkdtemp(prefix="tms-live-py-")
    init_db(str(Path(tmp) / "live.db"))
    try:
        tenant = await TmsClient.create_tenant(base_url=config.tms_base_url, name="Dellivery NDR Rescue")
        assert tenant.get("api_key"), "Expected tenant api_key"
        client = TmsClient(base_url=config.tms_base_url, api_key=tenant["api_key"])

        page1 = await client.get_ndr_page(page=1, per_page=50, status="open")
        assert isinstance(page1.get("data"), list) and len(page1["data"]) > 0
        page2 = await client.get_ndr_page(page=page1["next_page"], per_page=50, status="open") if page1.get("next_page") else None
        paginated_sample = await client.get_all_ndrs(status="open", per_page=50, max_pages=3)
        assert len(paginated_sample) >= len(page1["data"])
        sample_awb = page1["data"][0]["awb"]
        by_awb = await client.get_ndr_by_awb(sample_awb)
        assert by_awb and by_awb["awb"] == sample_awb

        pin_ok = await client.check_pincode("560038")
        pin_bad = await client.check_pincode("000000")
        assert pin_ok.get("serviceable") is True
        assert pin_bad.get("serviceable") is False

        valid_date = valid_reattempt_dates(ist_ymd())[0]
        ndr1 = await client.create_sandbox_ndr(reason_code="CUSTOMER_NOT_REACHABLE", language="en", customer_name="M2 Reattempt")
        w1a = await execute_write(
            client=client,
            conversation_id="m2_1",
            awb=ndr1["awb"],
            action="reattempt",
            payload={"date": valid_date, "slot": "morning", "note": "M2 verify"},
        )
        w1b = await execute_write(
            client=client,
            conversation_id="m2_1",
            awb=ndr1["awb"],
            action="reattempt",
            payload={"date": valid_date, "slot": "morning", "note": "M2 verify"},
        )
        assert w1b["deduped"] is True
        raw_replay = await client.reattempt(ndr1["awb"], {"date": valid_date, "slot": "morning", "note": "M2 verify"}, w1a["idempotencyKey"])
        assert raw_replay["status"] == "REATTEMPT_SCHEDULED"
        snap1 = await client.get_shipment(ndr1["awb"])
        assert (snap1.get("next_attempt") or {}).get("date") == valid_date

        ndr2 = await client.create_sandbox_ndr(reason_code="ADDRESS_ISSUE", language="en", customer_name="M2 Address")
        addr_payload = {"line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM", "city": "Bengaluru", "pincode": "560038"}
        w2a = await execute_write(
            client=client,
            conversation_id="m2_2",
            awb=ndr2["awb"],
            action="address_update",
            payload=addr_payload,
        )
        addr_replay = await client.update_address(ndr2["awb"], addr_payload, w2a["idempotencyKey"])
        assert (addr_replay.get("address") or {}).get("pincode") == "560038"
        snap2 = await client.get_shipment(ndr2["awb"])
        assert (snap2.get("address") or {}).get("pincode") == "560038"

        ndr3 = await client.create_sandbox_ndr(reason_code="COD_NOT_READY", language="en", customer_name="M2 Prepaid")
        await execute_write(client=client, conversation_id="m2_3", awb=ndr3["awb"], action="prepaid", payload={})
        snap3 = await client.get_shipment(ndr3["awb"])
        assert str(snap3.get("payment_mode") or "").startswith("PREPAID")

        ndr4 = await client.create_sandbox_ndr(reason_code="CUSTOMER_REFUSED", language="en", customer_name="M2 RTO")
        await execute_write(client=client, conversation_id="m2_4", awb=ndr4["awb"], action="rto", payload={"reason": "Customer declined"})
        snap4 = await client.get_shipment(ndr4["awb"])
        assert snap4.get("status") == "RTO_CONFIRMED"

        ndr5 = await client.create_sandbox_ndr(reason_code="CUSTOMER_NOT_REACHABLE", language="en", customer_name="M2 OptOut")
        await execute_write(client=client, conversation_id="m2_5", awb=ndr5["awb"], action="opt_out", payload={})
        snap5 = await client.get_shipment(ndr5["awb"])
        assert snap5.get("opted_out") is True

        invalid_client = TmsClient(base_url=config.tms_base_url, api_key="invalid-phase5-key", max_attempts=2)
        invalid_status = None
        try:
            await invalid_client.get_shipment(ndr1["awb"])
        except TmsError as exc:
            invalid_status = exc.status
            assert exc.status in (401, 403) and exc.retryable is False
        assert invalid_status in (401, 403)

        print(
            json.dumps(
                {
                    "ok": True,
                    "page1Count": len(page1["data"]),
                    "page2Count": len((page2 or {}).get("data") or []),
                    "paginated3PagesCount": len(paginated_sample),
                    "nextPageAfter1": page1.get("next_page"),
                    "pin560038": pin_ok.get("serviceable"),
                    "pin000000": pin_bad.get("serviceable"),
                    "invalidKeyStatus": invalid_status,
                    "reattempt": {"awb": ndr1["awb"], "status": snap1.get("status"), "next_attempt": snap1.get("next_attempt"), "deduped": w1b["deduped"]},
                    "address": {"awb": ndr2["awb"], "pincode": (snap2.get("address") or {}).get("pincode")},
                    "prepaid": {"awb": ndr3["awb"], "payment_mode": snap3.get("payment_mode")},
                    "rto": {"awb": ndr4["awb"], "status": snap4.get("status")},
                    "opt_out": {"awb": ndr5["awb"], "opted_out": snap5.get("opted_out")},
                },
                indent=2,
            )
        )
    finally:
        reset_db_handle()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
