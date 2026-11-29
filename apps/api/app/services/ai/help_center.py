"""Infinity Billing Help Center content for Infinity AI.

Small, versioned, bilingual articles retrieved by keyword overlap — the
corpus is small enough that embeddings would add infrastructure without
improving answers. Only the top matches are sent to the model, never the
whole corpus. Update an article by editing it here and bumping `updated`.
`audience` controls whether the customer assistant may use it.
"""

import re
from dataclasses import dataclass
from typing import Literal

from app.services.ai.language import Language


@dataclass(frozen=True)
class HelpArticle:
    id: str
    audience: Literal["operator", "customer", "all"]
    updated: str
    keywords: str
    title_en: str
    body_en: str
    title_sw: str
    body_sw: str

    def title(self, language: Language) -> str:
        return self.title_sw if language == "sw" else self.title_en

    def body(self, language: Language) -> str:
        return self.body_sw if language == "sw" else self.body_en


ARTICLES: tuple[HelpArticle, ...] = (
    HelpArticle(
        id="payments-how-they-work",
        audience="operator",
        updated="2026-11-29",
        keywords=(
            "payment payments collection collections mobile money stk push mpesa tigo airtel "
            "halopesa "
            "malipo makusanyo pesa simu status pending completed failed"
        ),
        title_en="How customer payments work",
        body_en=(
            "Customers pay by mobile money. A payment request (STK push) is sent to the customer's "
            "phone; "
            "they approve it with their PIN. The payment then moves through statuses: Created → "
            "STK sent → "
            "Pending/In progress → Completed, or ends as Failed, Cancelled, Customer cancelled, "
            "Declined, "
            "Rejected or Expired. Only a Completed payment counts as revenue and activates the "
            "customer's "
            "package. Ambiguous or Requires review means the provider's result needs checking — "
            "Infinity "
            "Billing re-checks these automatically; never ask the customer to pay twice for the "
            "same order. "
            "See Billing → Collections for each payment."
        ),
        title_sw="Jinsi malipo ya wateja yanavyofanya kazi",
        body_sw=(
            "Wateja hulipa kwa pesa za simu. Ombi la malipo (STK push) hutumwa kwenye simu ya "
            "mteja, naye "
            "huidhinisha kwa PIN yake. Malipo hupitia hali hizi: Imeundwa → STK imetumwa → "
            "Inasubiri/"
            "Inachakatwa → Imekamilika, au huishia Imeshindwa, Imeghairiwa, Mteja ameghairi, "
            "Imekataliwa au "
            "Muda umeisha. Malipo Yaliyokamilika pekee ndiyo huhesabiwa kama mapato na huwasha "
            "kifurushi cha "
            "mteja. Haijulikani au Inahitaji ukaguzi maana yake jibu la mtoa huduma linahitaji "
            "kukaguliwa — "
            "Infinity Billing hukagua tena yenyewe; usimwombe mteja alipe mara mbili kwa oda "
            "ileile. Angalia "
            "Bili → Makusanyo kwa kila malipo."
        ),
    ),
    HelpArticle(
        id="paid-but-not-active",
        audience="all",
        updated="2026-11-29",
        keywords=(
            "paid but not active not working subscription not activated amelipa haijaanza haija "
            "activate "
            "huduma haifanyi kazi internet haifanyi"
        ),
        title_en="Customer paid but the service isn't active",
        body_en=(
            "First check the payment's status. If it is still Pending/In progress, the provider "
            "hasn't "
            "confirmed it yet — wait a few minutes; it is re-checked automatically. If it is "
            "Completed but "
            "the package isn't active, ask the customer to reconnect to the WiFi and open the "
            "login page "
            "again. If it still doesn't work, contact Infinity Billing support with the payment "
            "reference. "
            "Do not ask the customer to pay again."
        ),
        title_sw="Mteja amelipa lakini huduma haijaanza",
        body_sw=(
            "Kwanza angalia hali ya malipo. Kama bado Inasubiri/Inachakatwa, mtoa huduma "
            "hajathibitisha bado "
            "— subiri dakika chache; hukaguliwa tena yenyewe. Kama Imekamilika lakini kifurushi "
            "hakijawaka, "
            "mwambie mteja ajiunge tena na WiFi na afungue ukurasa wa kuingia upya. Ikiendelea "
            "kushindikana, "
            "wasiliana na msaada wa Infinity Billing ukiwa na kumbukumbu ya malipo. Usimwombe "
            "mteja alipe "
            "tena."
        ),
    ),
    HelpArticle(
        id="withdrawals",
        audience="operator",
        updated="2026-11-29",
        keywords=(
            "withdraw withdrawal withdrawals payout payouts wallet balance settle settlement otp "
            "utoaji kutoa pesa pochi salio"
        ),
        title_en="Withdrawals and your wallet",
        body_en=(
            "If your business uses the platform-managed wallet, completed payments build your "
            "available "
            "balance. Only the business owner can request a withdrawal, from Billing → "
            "Withdrawals, and must "
            "confirm it with a one-time code. Larger withdrawals may need platform approval before "
            "they are "
            "sent. Statuses: Pending approval → Approved → Processing → Successful, or "
            "Rejected/Failed. "
            "Processing and Ambiguous withdrawals are checked with the provider automatically — "
            "never "
            "request the same withdrawal twice. Infinity AI can explain a withdrawal's status but "
            "can never "
            "request or approve one."
        ),
        title_sw="Utoaji na pochi yako",
        body_sw=(
            "Kama biashara yako inatumia pochi inayosimamiwa na jukwaa, malipo yaliyokamilika "
            "huongeza salio "
            "linalopatikana. Mmiliki wa biashara pekee ndiye anaweza kuomba utoaji, kupitia Bili → "
            "Utoaji wa Fedha, "
            "na lazima athibitishe kwa msimbo wa mara moja. Utoaji mkubwa unaweza kuhitaji idhini "
            "ya jukwaa "
            "kabla ya kutumwa. Hali: Inasubiri idhini → Imeidhinishwa → Inachakatwa → Imefanikiwa, "
            "au "
            "Imekataliwa/Imeshindwa. Utoaji unaochakatwa au usiojulikana hukaguliwa na mtoa huduma "
            "yenyewe — "
            "usiombe utoaji uleule mara mbili. Infinity AI inaweza kueleza hali ya utoaji lakini "
            "haiwezi "
            "kuuomba wala kuuidhinisha."
        ),
    ),
    HelpArticle(
        id="payment-gateways",
        audience="operator",
        updated="2026-11-29",
        keywords=(
            "gateway gateways payment gateway selcom own gateway credentials test connection "
            "default "
            "lango la malipo vitambulisho"
        ),
        title_en="Payment gateways",
        body_en=(
            "By default you collect through the Infinity Billing Gateway, managed by the platform. "
            "You can "
            "also connect your own payment provider under Payment Infrastructure → Payment "
            "Gateways. Credentials are "
            "encrypted and never shown again in full. After connecting, use Test connection; a "
            "gateway must "
            "be Connected before it can be your default. Statuses: Connected, Not verified, "
            "Invalid "
            "credentials, Provider unavailable, Configuration incomplete. Only the owner or an "
            "admin can "
            "change gateways."
        ),
        title_sw="Malango ya malipo",
        body_sw=(
            "Kwa kawaida unakusanya kupitia Lango la Infinity Billing, linalosimamiwa na jukwaa. "
            "Unaweza pia "
            "kuunganisha mtoa huduma wako chini ya Miundombinu ya Malipo → Njia za Malipo. "
            "Vitambulisho husimbwa fiche na "
            "havionyeshwi tena kikamilifu. Baada ya kuunganisha, tumia Jaribu muunganisho; lango "
            "lazima liwe "
            "Limeunganishwa kabla ya kuwa chaguo-msingi. Hali: Limeunganishwa, Halijathibitishwa, "
            "Vitambulisho si sahihi, Mtoa huduma hapatikani, Usanidi haujakamilika. Mmiliki au "
            "msimamizi pekee "
            "ndiye anaweza kubadilisha malango."
        ),
    ),
    HelpArticle(
        id="packages",
        audience="operator",
        updated="2026-11-29",
        keywords=(
            "package packages plan plans price duration data speed create kifurushi vifurushi bei"
        ),
        title_en="WiFi packages",
        body_en=(
            "Packages are the WiFi plans you sell: price in TZS, duration, optional data limit and "
            "speed, and "
            "how many devices can use them. Activation can be immediate (starts at payment) or on "
            "first use. "
            "Owners and admins manage packages under Billing → Packages. Draft and archived "
            "packages are not "
            "offered to customers."
        ),
        title_sw="Vifurushi vya WiFi",
        body_sw=(
            "Vifurushi ni mipango ya WiFi unayouza: bei kwa TZS, muda, kikomo cha data na kasi (si "
            "lazima), "
            "na idadi ya vifaa. Kinaweza kuanza mara moja (wakati wa malipo) au kwa matumizi ya "
            "kwanza. "
            "Mmiliki na wasimamizi husimamia vifurushi chini ya Bili → Vifurushi. Vifurushi vya "
            "rasimu au "
            "vilivyohifadhiwa haviuzwi kwa wateja."
        ),
    ),
    HelpArticle(
        id="vouchers",
        audience="all",
        updated="2026-11-29",
        keywords="voucher vouchers code redeem batch vocha msimbo",
        title_en="Vouchers",
        body_en=(
            "Vouchers are prepaid codes for a package. Staff generate them in batches under "
            "Billing → "
            "Vouchers. A customer enters the code on the WiFi login page to start the package. "
            "Statuses: "
            "Unused, Used, Expired, Void. A used or void code can't be redeemed again."
        ),
        title_sw="Vocha",
        body_sw=(
            "Vocha ni misimbo ya kulipia kabla kwa kifurushi. Wafanyakazi huzitengeneza kwa "
            "makundi chini ya "
            "Bili → Vocha. Mteja huweka msimbo kwenye ukurasa wa kuingia wa WiFi ili kuanza "
            "kifurushi. Hali: "
            "Haijatumika, Imetumika, Muda umeisha, Imebatilishwa. Msimbo uliotumika au "
            "kubatilishwa hauwezi "
            "kutumika tena."
        ),
    ),
    HelpArticle(
        id="routers",
        audience="operator",
        updated="2026-11-29",
        keywords=(
            "router routers mikrotik add router wireguard radius hotspot offline online network "
            "agent "
            "ruta mtandao monitoring"
        ),
        title_en="Routers and network monitoring",
        body_en=(
            "Add a MikroTik RouterOS 7 router under Network → MikroTik Routers → Add Router; the "
            "wizard generates the "
            "WireGuard, RADIUS, hotspot and walled-garden configuration to paste into the router. "
            "Live router "
            "status (online/offline, last seen) appears only when network monitoring through the "
            "Network "
            "Agent is connected. Without it, Infinity Billing shows routers as registered but "
            "cannot report "
            "whether they are up."
        ),
        title_sw="Ruta na ufuatiliaji wa mtandao",
        body_sw=(
            "Ongeza ruta ya MikroTik RouterOS 7 chini ya Mtandao → Ruta za MikroTik → Ongeza Ruta; "
            "mchakato hutengeneza "
            "usanidi wa WireGuard, RADIUS, hotspot na walled garden wa kubandika kwenye ruta. Hali "
            "ya ruta "
            "(mtandaoni/nje ya mtandao, ilionekana mwisho) huonekana tu ufuatiliaji wa mtandao "
            "kupitia "
            "Network Agent ukiwa umeunganishwa. Bila hivyo, Infinity Billing huonyesha ruta "
            "zilizosajiliwa "
            "lakini haiwezi kusema kama zinafanya kazi."
        ),
    ),
    HelpArticle(
        id="subscriptions",
        audience="all",
        updated="2026-11-29",
        keywords=(
            "subscription subscriptions expire expiry expired active usajili unaisha muda umeisha"
        ),
        title_en="Subscriptions",
        body_en=(
            "A subscription is a customer's active package. Statuses: Pending (waiting for payment "
            "or first "
            "use), Active, Expired, Suspended, Cancelled, Quota exceeded. Infinity Billing is "
            "prepaid: when a "
            "subscription expires the customer buys a new package; there are no invoices or debts."
        ),
        title_sw="Usajili",
        body_sw=(
            "Usajili ni kifurushi kinachotumika na mteja. Hali: Inasubiri (malipo au matumizi ya "
            "kwanza), "
            "Hai, Muda umeisha, Imesimamishwa, Imeghairiwa, Kikomo kimefikiwa. Infinity Billing ni "
            "ya "
            "kulipia kabla: usajili ukiisha mteja hununua kifurushi kipya; hakuna ankara wala "
            "madeni."
        ),
    ),
    HelpArticle(
        id="wifi-troubleshooting",
        audience="all",
        updated="2026-11-29",
        keywords=(
            "wifi not connecting slow internet login page captive portal connect troubleshoot "
            "restart "
            "haiunganishi polepole ukurasa wa kuingia"
        ),
        title_en="WiFi troubleshooting",
        body_en=(
            "1) Make sure you're connected to the right WiFi network. 2) Open any website; the "
            "login page "
            "should appear — if not, open a plain http:// address. 3) Turn WiFi off and on, or "
            "forget the "
            "network and reconnect. 4) Check your package hasn't expired or used up its data. 5) "
            "If many "
            "customers are affected at once, it's likely a network outage — contact the provider's "
            "support."
        ),
        title_sw="Utatuzi wa matatizo ya WiFi",
        body_sw=(
            "1) Hakikisha umeunganishwa na mtandao sahihi wa WiFi. 2) Fungua tovuti yoyote; "
            "ukurasa wa kuingia "
            "unapaswa kutokea — usipotokea, fungua anwani ya kawaida ya http://. 3) Zima na uwashe "
            "WiFi, au "
            "sahau mtandao kisha ujiunge upya. 4) Hakikisha kifurushi chako hakijaisha muda wala "
            "data. 5) "
            "Wateja wengi wakiathirika kwa wakati mmoja, huenda ni hitilafu ya mtandao — wasiliana "
            "na msaada "
            "wa mtoa huduma."
        ),
    ),
    HelpArticle(
        id="account-status",
        audience="operator",
        updated="2026-11-29",
        keywords="account pending review verification approved rejected suspended more information "
        "akaunti uthibitisho imesimamishwa",
        title_en="Business account status",
        body_en=(
            "New businesses are reviewed by Infinity Billing before they can use the dashboard. "
            "Statuses: "
            "Pending verification, More information required, Active, Rejected, Suspended. "
            "Collections and "
            "payouts are enabled separately from approval."
        ),
        title_sw="Hali ya akaunti ya biashara",
        body_sw=(
            "Biashara mpya hukaguliwa na Infinity Billing kabla ya kutumia dashibodi. Hali: "
            "Inasubiri "
            "uthibitisho, Taarifa zaidi zinahitajika, Hai, Imekataliwa, Imesimamishwa. Makusanyo "
            "na malipo "
            "huwezeshwa tofauti na idhini."
        ),
    ),
    HelpArticle(
        id="roles",
        audience="operator",
        updated="2026-11-29",
        keywords=(
            "role roles permission permissions staff owner admin accountant technician cashier "
            "customer care ruhusa nafasi"
        ),
        title_en="Staff roles",
        body_en=(
            "Owner: everything, including withdrawals. Admin: manages packages, gateways and staff "
            "work. "
            "Accountant: wallet, withdrawals history and gateway status. Network technician: "
            "routers. "
            "Customer care and cashier: customers, payments, subscriptions and vouchers. Infinity "
            "AI only "
            "shows you what your role can already see."
        ),
        title_sw="Nafasi za wafanyakazi",
        body_sw=(
            "Mmiliki: kila kitu, pamoja na utoaji. Msimamizi: husimamia vifurushi, malango na kazi "
            "za "
            "wafanyakazi. Mhasibu: pochi, historia ya utoaji na hali ya malango. Fundi wa mtandao: "
            "ruta. "
            "Huduma kwa wateja na keshia: wateja, malipo, usajili na vocha. Infinity AI "
            "hukuonyesha tu kile "
            "nafasi yako tayari inaruhusiwa kuona."
        ),
    ),
    HelpArticle(
        id="contact-support",
        audience="all",
        updated="2026-11-29",
        keywords="support help contact ticket problem issue escalate msaada tatizo wasiliana",
        title_en="Getting help from support",
        body_en=(
            "Infinity AI can prepare a message to Infinity Billing support for you to review and "
            "send. "
            "Include the payment reference, router name or customer number involved. Support "
            "ticket "
            "tracking isn't available in the dashboard yet; replies come by email."
        ),
        title_sw="Kupata msaada",
        body_sw=(
            "Infinity AI inaweza kukuandalia ujumbe kwa msaada wa Infinity Billing ili uukague na "
            "kuutuma. "
            "Weka kumbukumbu ya malipo, jina la ruta au namba ya mteja husika. Ufuatiliaji wa "
            "tiketi za "
            "msaada haupatikani kwenye dashibodi bado; majibu huja kwa barua pepe."
        ),
    ),
)

_WORD = re.compile(r"[a-zA-Z0-9]+")


def _terms(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2}


def search(
    query: str, *, language: Language, audience: Literal["operator", "customer"], limit: int = 3
) -> list[dict[str, str]]:
    q = _terms(query)
    if not q:
        return []
    scored: list[tuple[int, HelpArticle]] = []
    for article in ARTICLES:
        if audience == "customer" and article.audience == "operator":
            continue
        keywords = _terms(article.keywords)
        text = _terms(f"{article.title_en} {article.title_sw} {article.body_en} {article.body_sw}")
        score = 3 * len(q & keywords) + len(q & text)
        if score:
            scored.append((score, article))
    scored.sort(key=lambda pair: -pair[0])
    return [
        {
            "article": a.id,
            "title": a.title(language),
            "content": a.body(language),
            "updated": a.updated,
        }
        for _, a in scored[:limit]
    ]
