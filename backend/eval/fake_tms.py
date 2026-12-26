"""In-process deterministic TMS test double for high-speed 300-sample eval harness."""

from __future__ import annotations

import re
from typing import Any


class FakeTms:
    def __init__(self, *, reject_pincodes: list[str] | None = None) -> None:
        self.reject_pincodes = set(reject_pincodes or ["999999", "000000", "111111"])
        self.shipments: dict[str, dict[str, Any]] = {}
        self.writes: list[dict[str, Any]] = []

    def _ensure(self, awb: str) -> dict[str, Any]:
        if awb not in self.shipments:
            self.shipments[awb] = {
                "awb": awb,
                "status": "NDR",
                "payment_mode": "COD",
                "cod_amount": 499,
                "address": {"line1": "10, Eval Street", "city": "Bengaluru", "pincode": "560001"},
                "next_attempt": None,
                "payment_link": None,
                "opted_out": False,
                "timeline": [],
            }
        return self.shipments[awb]

    async def check_pincode(self, pincode: str) -> dict[str, Any]:
        valid = bool(re.match(r"^\d{6}$", str(pincode)))
        return {"pincode": str(pincode), "valid": valid, "serviceable": valid and str(pincode) not in self.reject_pincodes}

    async def get_shipment(self, awb: str) -> dict[str, Any]:
        return dict(self._ensure(awb))

    async def get_ndr_by_awb(self, awb: str) -> dict[str, Any]:
        return {"ndr_id": f"NDR-{awb}", "awb": awb, "brand": "EvalBrand", "reason_code": "CUSTOMER_NOT_REACHABLE", "customer": {}, "address": self._ensure(awb)["address"]}

    async def reattempt(self, awb: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        s = self._ensure(awb)
        self.writes.append({"action": "reattempt", "awb": awb, "payload": payload, "idempotencyKey": idempotency_key})
        s["status"] = "REATTEMPT_SCHEDULED"
        s["next_attempt"] = {"date": payload.get("date"), "slot": payload.get("slot")}
        s["timeline"].append({"event": "REATTEMPT_SCHEDULED", "detail": f"{payload.get('date')} {payload.get('slot')}"})
        return dict(s)

    async def update_address(self, awb: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        s = self._ensure(awb)
        self.writes.append({"action": "address_update", "awb": awb, "payload": payload, "idempotencyKey": idempotency_key})
        s["address"] = {**s["address"], **payload}
        return dict(s)

    async def set_prepaid(self, awb: str, idempotency_key: str) -> dict[str, Any]:
        s = self._ensure(awb)
        self.writes.append({"action": "prepaid", "awb": awb, "payload": {}, "idempotencyKey": idempotency_key})
        s["payment_mode"] = "PREPAID_PENDING"
        s["payment_link"] = f"https://pay.dellivery.example/{awb}"
        return dict(s)

    async def confirm_rto(self, awb: str, reason: str, idempotency_key: str) -> dict[str, Any]:
        s = self._ensure(awb)
        self.writes.append({"action": "rto", "awb": awb, "payload": {"reason": reason}, "idempotencyKey": idempotency_key})
        s["status"] = "RTO_CONFIRMED"
        return dict(s)

    async def opt_out(self, awb: str, idempotency_key: str) -> dict[str, Any]:
        s = self._ensure(awb)
        self.writes.append({"action": "opt_out", "awb": awb, "payload": {}, "idempotencyKey": idempotency_key})
        s["opted_out"] = True
        return dict(s)
