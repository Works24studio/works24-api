import re
from decimal import Decimal, ROUND_HALF_UP
import httpx
from app.core.config import settings

GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
GSTIN_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

INDIAN_STATE_CODES: dict[str, str] = {
    "01": "Jammu & Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra & Nagar Haveli and Daman & Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman & Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
}


def verify_gstin_checksum(gstin: str) -> bool:
    if len(gstin) != 15:
        return False
    factor = 1
    total = 0
    for ch in gstin[:14]:
        code_point = GSTIN_CHARSET.index(ch)
        digit = factor * code_point
        digit = (digit // 36) + (digit % 36)
        total += digit
        factor = 2 if factor == 1 else 1
    remainder = total % 36
    check_char = GSTIN_CHARSET[(36 - remainder) % 36]
    return gstin[14] == check_char


def validate_gstin_format(raw_gstin: str) -> tuple[bool, str, str]:
    gstin = (raw_gstin or "").strip().upper()
    if len(gstin) != 15:
        return False, gstin, "GSTIN must be exactly 15 alphanumeric characters."
    if not GSTIN_REGEX.match(gstin):
        return False, gstin, "Invalid 15-character Indian GSTIN format."
    state_code = gstin[:2]
    if state_code not in INDIAN_STATE_CODES:
        return False, gstin, f"Unknown Indian state code '{state_code}' in GSTIN."
    if not verify_gstin_checksum(gstin):
        return False, gstin, "Invalid GSTIN checksum digit. Please verify the 15th character."
    return True, gstin, "Valid 15-character GSTIN format."


async def lookup_gstin_details(
    raw_gstin: str,
    fallback_company_name: str = "",
    fallback_city: str = "",
) -> dict:
    is_valid, gstin, message = validate_gstin_format(raw_gstin)
    if not is_valid:
        raise ValueError(message)

    state_code = gstin[:2]
    state_name = INDIAN_STATE_CODES[state_code]
    pan_extracted = gstin[2:12]

    # If external GST API is configured, query live taxpayer registry
    if settings.GSTIN_LOOKUP_API_URL and settings.GSTIN_LOOKUP_API_KEY:
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(
                    settings.GSTIN_LOOKUP_API_URL,
                    params={"gstin": gstin},
                    headers={"Authorization": f"Bearer {settings.GSTIN_LOOKUP_API_KEY}"},
                )
                if resp.status_code == 200:
                    payload = resp.json()
                    data = payload.get("data") or payload
                    addr = data.get("pradr", {}).get("addr", {}) if isinstance(data.get("pradr"), dict) else {}
                    line1 = ", ".join(
                        p for p in [addr.get("bno"), addr.get("flno"), addr.get("bnm"), addr.get("st")] if p
                    )
                    line2 = ", ".join(p for p in [addr.get("loc"), addr.get("dst")] if p)
                    return {
                        "valid": True,
                        "gstin": gstin,
                        "pan": pan_extracted,
                        "legal_business_name": data.get("lgnm") or data.get("tradeNam") or fallback_company_name,
                        "address_line_1": line1 or "",
                        "address_line_2": line2 or "",
                        "city": addr.get("dst") or addr.get("loc") or fallback_city or "",
                        "state": state_name,
                        "state_code": state_code,
                        "pincode": str(addr.get("pncd") or ""),
                        "source": "GST_REGISTRY_API",
                    }
        except Exception:
            pass

    return {
        "valid": True,
        "gstin": gstin,
        "pan": pan_extracted,
        "legal_business_name": fallback_company_name,
        "address_line_1": "",
        "address_line_2": "",
        "city": fallback_city or "",
        "state": state_name,
        "state_code": state_code,
        "pincode": "",
        "source": "FORMAT_AND_STATE_VERIFIED",
    }


def compute_gst_breakup(
    taxable_amount: Decimal,
    buyer_state_code: str | None,
) -> dict:
    """
    Applies 18% GST on taxable amount:
    - Intra-state (same state code as VAM / Works24 registered state '07'): 9% CGST + 9% SGST
    - Inter-state (different state code): 18% IGST
    """
    taxable = taxable_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    seller_code = (settings.WORKS24_REGISTERED_STATE_CODE or "07").strip()
    target_code = (buyer_state_code or seller_code).strip()

    is_intra_state = target_code == seller_code
    if is_intra_state:
        cgst = (taxable * Decimal("0.09")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sgst = (taxable * Decimal("0.09")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        igst = Decimal("0.00")
    else:
        cgst = Decimal("0.00")
        sgst = Decimal("0.00")
        igst = (taxable * Decimal("0.18")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    total = (taxable + cgst + sgst + igst).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "taxable_amount_inr": taxable,
        "gst_rate": Decimal("18.00"),
        "is_intra_state": is_intra_state,
        "cgst_amount_inr": cgst,
        "sgst_amount_inr": sgst,
        "igst_amount_inr": igst,
        "total_amount_inr": total,
    }