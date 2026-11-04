# Getting Webull Canada API access: step by step

Goal: a Webull Canada **non-registered cash** account, approved for the Trading API, plus **written permission**
for your own software to place orders. Until step 6 is done, the project stays in paper mode.

Menu names below come from Webull's developer docs and public descriptions and are **not verified for Canada**.
If a menu isn't there, go to step 5 and ask support.

## 1. Open the right account
1. Install the Webull app (Canada) or go to webull.ca. Sign up.
2. Complete identity verification. As a regulated broker, Webull will ask for ID and your SIN; give these only
   to Webull, never to this project or any chat.
3. Choose **Cash account, non-registered**. Not margin: no borrowing, and no pattern-day-trader rules. Not
   TFSA: active trading there risks business-income tax you'd be personally liable for.
4. Turn on two-factor authentication and set a trading PIN.

## 2. Fund it, small
- Link your bank and deposit **$100–$300** from chequing, not from the TFSA. Webull's API FAQ mentions a $100
  minimum account value to qualify for API approval.
- This money can stay uninvested while paper testing continues.

## 3. Check what Webull charges
On webull.ca, open *Pricing* and the *Fee Schedule*. Note the USD/CAD conversion fee and any regulatory fees.
Commissions on CA and US stocks/ETFs are listed as $0.

## 4. Apply for the API (desktop website, not the app)
1. Log into webull.ca on a computer.
2. Click your avatar (top right). Look for **Developer Tool / OpenAPI Management / My Application**.
3. Apply as an **individual** for the **Trading API**. Request the **sandbox/test environment** first if offered.
4. Approval reportedly takes 1–2 business days. You'll receive an **App Key** and **App Secret**.
5. Screenshot the approval page, with the key values hidden.

**Never paste the App Key, App Secret or trading PIN into chat, email, code or this repository.** When the
adapter is built, they go into your OS keychain (`secretstore.py`) or the cloud provider's secret manager.

## 5. Ask for written permission (email support@webull.ca)

> Subject: OpenAPI order placement by my own software, Canadian cash account
>
> Hello, I hold (or am opening) a Webull Securities (Canada) non-registered cash account.
> Please confirm in writing:
> 1. Is the Trading API (OpenAPI) available to Webull Securities (Canada) clients, and how do I apply?
> 2. Does the client agreement permit orders placed automatically by software I write and run myself for my
>    own account? Which section of the agreement governs this?
> 3. Can API orders be placed on Canadian marketplaces (TSX, TSXV, CSE) as well as US marketplaces?
> 4. Are fractional US shares available through the API?
> 5. What are the API rate limits, and are there fees for API orders or real-time market data via the API?
> 6. Are there any day-trading or order-frequency restrictions for a cash account?
>
> Thank you.

Save the reply as a PDF.

## 6. Hand the evidence to the project
Save these **outside Git**, for example `private/broker-permission/`, which is git-ignored:
- Webull's written reply (PDF)
- the relevant client-agreement section
- the API approval screenshot

Then tell me. I'll record the reference in your owner profile (`broker_permission_status`) and build the adapter
in this order:
1. **Read-only:** balances, positions, orders, fills; reconcile against the internal book.
2. **Sandbox orders:** if Webull offers a test environment.
3. **Live, smallest size,** only after you explicitly say so, with the kill switch, your daily loss limit
   (the smaller of $100 or 10%), whole-share and cash-only rules active.

**Update 2026-11-04:** Webull's OpenAPI has a sandbox (paper) environment, `api.sandbox.webull.com`, for
US stocks and ETFs. Canada is not documented. The sandbox adapter and daily mirror are built; see
`docs/paper_trading.md` for the steps that need you.

## Your settings (recorded 2026-10-30)
In `config/owner-profile.toml`: province **ON** (5.05% lowest Ontario rate), daily loss limit **$100**,
account type **NON_REGISTERED**, broker **WEBULL_CA**, permission **PENDING**.
A 10% percentage limit was added on 2026-10-30; the smaller of $100 and 10% of start-of-day equity applies.
