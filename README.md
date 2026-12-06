# Wifaq

Team Wifaq · CIH University Hackathon Tour 2026 · Al Akhawayn University

Wifaq helps neighborhood shops and suppliers agree on what arrived and pay for the accepted stock. The app includes business review, a supplier directory, simulated membership and wallet checkout, order reserves, QR check-in, settlement, dispute review, and supplier payout tracking.

[Pitch deck](https://www.canva.com/d/U50HrTZiESW1uRM) · [Mobile wireframes](docs/Wifaq-Wireframes.pdf) · [API integration note PDF](docs/Wifaq-API-Integration.pdf)

## Hosted demo

Open [Wifaq on Vercel](https://wifaq-hackathon.vercel.app/). Use only fictional information and the sample payment details. The hosted deployment uses a dedicated Neon PostgreSQL database. The demo logins are shared separately.

For a separate Vercel deployment, use `wifaq-app` as the root directory. Set `DATABASE_URL`, `WIFAQ_SECRET_KEY`, and `WIFAQ_HOSTED_DEMO=1` in its environment. Apply migrations and seed a fresh fictional database before the first deploy. Vercel collects the Django static assets during the build. Development uses SQLite by default.

## Wifaq Help

Sign in and open **Wifaq Help** from the account menu. Suggested questions use the built-in guide. To enable Gemini for typed questions, set `GEMINI_API_KEY` in the server environment and redeploy. On Vercel, use a sensitive Production variable. The built-in guide remains available while Gemini is unconfigured.

## Run the fictional jury demo

Requires Python 3.10+ and Bash. From the repository root:

```bash
python3 -m venv wifaq-app/.venv
wifaq-app/.venv/bin/python -m pip install -r wifaq-app/requirements.txt
bash wifaq-pitch/run-demo.sh
```

The launcher creates an isolated database with fictional verification records and prints the local sign-ins and role links. Open http://127.0.0.1:8774. Use separate browser profiles for the shop, supplier, and support reviewer. Use the sample card or Fatourati details shown on the gateway.

1. As the shop owner, activate membership and open the supplier catalogue. Atlas Dairy Supply has milk at 60 DH per carton.
2. As the supplier, accept the queued milk order. As the shop, top up 600 DH through demo checkout and reserve it on the order.
3. Generate the supplier QR and check in as the shop. Type the short code if your camera is unavailable.
4. Submit eight cartons, confirm the count as the supplier, and approve 480 DH as the shop. The receipt shows 120 DH returned.
5. Open the supplier's payout from the receipt. Request the payout, then simulate a deposit or a failed attempt. The payout links back to the order and settlement.
6. Open the separately seeded dispute as the reviewer. Read both statements and preview the resolution before recording it.

## API integration and tests

Read the [CIH API integration note](docs/API-INTEGRATION.md). All payment and identity activity uses demo data. To explore separate CIH-shaped response fixtures, run `python3 wifaq-demo/demo.py` from the root and use its printed loopback URL.

```bash
cd wifaq-app
.venv/bin/python manage.py test
```
