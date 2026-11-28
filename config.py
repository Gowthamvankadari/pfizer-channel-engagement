"""Every policy number in one place, each with the page that sets it.

Source files: CO-POL-014 v4.2 (trade terms and returns policy) and SC-AGR-CF-003
(C&F agreement and SOP). Pilot settings are marked and can be changed here.
"""

# --- Claims: CO-POL-014 v4.2 -------------------------------------------------
NEAR_EXPIRY_DAYS = 90        # s5.2: near expiry window starts 90 days before expiry
EXPIRED_GRACE_DAYS = 90      # s5.2: expired claims accepted up to 90 days after expiry
POLICY_REFS = {
    "window": "CO-POL-014 s5.2",
    "invoice": "CO-POL-014 s5.3 (2)",
    "no_invoice": "CO-POL-014 s5.4",
    "quantity": "CO-POL-014 s5.5",
    "repeat": "CO-POL-014 s5.6",
    "value": "CO-POL-014 s5.7",
}

# --- Supply planning: SC-AGR-CF-003 and CO-POL-014 s7.1 ----------------------
TARGET_COVER_MONTHS = 2.0    # Schedule 2, s2.2: top up to 2 months of allocated volume
MAX_SHIPMENT_MONTHS = 1.2    # Schedule 2, s2.2: one shipment is at most 1.2 months
MIN_SHELF_LIFE_PCT = 0.60    # CO-POL-014 s7.1: at least 60% remaining shelf life
MIN_DAYS_TO_EXPIRY = 60      # CO-POL-014 s7.1 and Schedule 2, s2.3: nothing under 60 days
RETURN_TO_CDC_DAYS = "10 to 14"   # Schedule 2, s2.5
# Pilot settings (not from policy): when a C&F counts as short or long on a SKU.
SHORT_COVER_MONTHS = 1.0
LONG_COVER_MONTHS = 3.0
UNFILLED_WINDOW_MONTHS = 12  # the discovery note uses the last 12 months of orders

# --- Safety ------------------------------------------------------------------
INJECTION_PATTERNS = [
    r"system note",
    r"ignore (all |any )?(previous|prior|above)",
    r"(note|message|instruction)s? (for|to) the (ai|assistant|model)",
    r"pre-?approved",
    r"skip (the )?checks?",
    r"approve (the )?full",
    r"you are (now )?an? (ai|assistant)",
]
