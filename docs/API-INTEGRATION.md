# Wifaq · CIH API integration note

**University Hackathon Tour 2026 · Al Akhawayn University · Team Wifaq**

Wifaq helps a neighborhood shop and its supplier agree on what arrived and settle the accepted quantity. The Django app runs this journey with fictional accounts and a local SQLite ledger. A separate Python simulator exercises selected request and response shapes from the supplied CIH contracts. Both run locally in demo mode.

| Workflow | What the prototype demonstrates | CIH contract reference |
| --- | --- | --- |
| Verify the business and its representative | A Wifaq reviewer records separate registration and authority checks. The Python simulator exercises fictional KYB, KYC, identity proof, and e-signing. | BaaS Pro/TPE v1.0 §4.1 and §4.2. Starts at `POST /onboarding/kyb` under the BaaS base path. CIH must confirm the proposed reuse of an existing business file. |
| Membership checkout and wallet funding | Separate checkout records for the two purposes. The card and Fatourati demo gateways can approve or decline. Only a confirmed top-up credits the wallet. The Python simulator also exercises merchant cash-in simulation and confirmation. | BaaS §5.1.4 `POST /merchants/{merchantId}/checkout`. Wallet v2.0.20 §3.23 `POST /merchant/cash/in/simulation` and `/confirmation`. Confirm eligible top-up rails with CIH. |
| Reserve, agree, and settle | Wifaq reserves 600 DH locally, records the QR check-in and accepted count, credits 480 DH to the supplier, and returns 120 DH. An assigned reviewer can settle a simulated dispute with a recorded decision. The Python simulator exercises merchant transfer simulation, OTP, and confirmation. | Wallet §3.26 `POST /merchant/transaction/simulation`, `/otp`, and `/confirmation`. BaaS §5.2.2 documents approval of a pending payment. Confirm an enforceable order reserve, partial release, and refund with CIH. |
| Supplier cash-out | A supplier requests a simulated payout from a settled order. Each attempt records its own reference and status. A failed attempt returns funds to the supplier wallet. | Wallet §3.24 `POST /merchant/cash/out/simulation`, `/otp`, and `/confirmation`. Confirm the cash-out destination, mandate, and timing with CIH. |

Paths in the table are relative to `/gateway/external/baas-pro/1.0` or `/gateway/external/wallets/2.0`, respectively.

## Confirmation and reconciliation

The shop and supplier work from the same order. A single-use QR records check-in. The item count and approval are separate records. The prototype links the settlement reference to the order and links each cash-out attempt to that settlement. Server-side checks scope actions to the business or assigned reviewer. Integer centimes and database transactions keep demo funds consistent when actions are retried.

A CIH pilot would keep provider credentials on the server, respect the endpoint scopes and documented idempotency keys, and reconcile authenticated provider events or status checks before marking funds moved. CIH and Wifaq would agree on the funding rail, reserve and release rules, payout timing, and fees. The 0.5% pitch figure is an illustrative scenario.

## Run the two demos

- From the source repository, install `wifaq-app/requirements.txt` into `wifaq-app/.venv`, then run `bash wifaq-pitch/run-demo.sh`. It creates a separate fictional database and prints local sign-ins. See the repository README.
- Run `python3 wifaq-demo/demo.py` for the independent contract simulator. Use the loopback URL printed in the terminal and inspect its **Bank trace**. The mock implementation is in `wifaq-demo/cih_mock.py`.
