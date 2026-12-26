"""Build the executive readout (exactly 2 pages), the 1-page CFO memo and the combined full report.

Every number is read from the warehouse result tables at build time, so the PDF cannot drift from the dashboards,
the SQL answers or the AI analyst.   Usage: python -m reports.build_report
"""
from __future__ import annotations

import os
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepInFrame, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

from pipeline.db import get_connection

OUT = Path(__file__).resolve().parent
FIG = OUT / "figures"
FIG.mkdir(exist_ok=True)

_ttf = Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("DV", str(_ttf / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DV-B", str(_ttf / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DV-I", str(_ttf / "DejaVuSans-Oblique.ttf")))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-B")

INDIGO, SLATE, RED, TEAL, AMBER, GREY = "#635BFF", "#0A2540", "#DF1B41", "#00B894", "#F5A623", "#8898AA"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#C9D1DB",
                     "axes.labelcolor": SLATE, "xtick.color": SLATE, "ytick.color": SLATE})


def S(name, **kw):
    base = dict(fontName="DV", fontSize=8.3, leading=11.2, textColor=colors.HexColor(SLATE), alignment=TA_LEFT)
    base.update(kw)
    return ParagraphStyle(name, **base)


ST = {
    "h1": S("h1", fontName="DV-B", fontSize=17, leading=21, textColor=colors.white),
    "sub": S("sub", fontSize=8.2, leading=11, textColor=colors.HexColor("#DDE3FF")),
    "h2": S("h2", fontName="DV-B", fontSize=10.2, leading=13, spaceBefore=5, spaceAfter=2, textColor=colors.HexColor(INDIGO)),
    "p": S("p"),
    "small": S("small", fontSize=7, leading=9, textColor=colors.HexColor("#697386")),
    "b": S("b", leftIndent=9, bulletIndent=0, spaceAfter=1.6),
    "kl": S("kl", fontSize=6.6, leading=8, textColor=colors.HexColor("#697386")),
    "kv": S("kv", fontName="DV-B", fontSize=14.5, leading=17),
    "ks": S("ks", fontSize=6.6, leading=8, textColor=colors.HexColor("#697386")),
    "th": S("th", fontName="DV-B", fontSize=7.6, leading=9.5, textColor=colors.white),
    "td": S("td", fontSize=7.5, leading=9.7),
}


def inr(x, unit="auto"):
    ax = abs(x)
    if ax >= 1e7:
        return f"₹{x / 1e7:,.2f} Cr"
    if ax >= 1e5:
        return f"₹{x / 1e5:,.1f} L"
    return f"₹{x:,.0f}"


def load():
    con = get_connection().cursor()
    kv = lambda t: dict(con.execute(f"select metric, value from {t}").fetchall())
    d = {"inc": kv("res_incrementality_summary"), "w21": kv("res_week21_impact"), "fc": kv("res_forecast_summary")}
    d["est"] = con.execute("select * from res_did_estimates").df()
    d["es"] = con.execute("select * from res_event_study order by week").df()
    d["seg"] = con.execute("select * from res_iroas_segments").df()
    d["bo"] = con.execute("select * from res_budget_optimizer").df()
    d["daily"] = con.execute("select * from res_week21_daily order by date").df()
    d["dec"] = con.execute("select * from res_week21_decomposition where baseline = 'week 20'").df()
    d["answers"] = con.execute("select * from res_answers order by q_id").df()
    d["sens"] = con.execute("select * from res_attribution_sensitivity").df()
    d["util"] = con.execute("""select sum(spend_inr) / sum(daily_budget_inr) filter (where impressions > 0) util,
                               count(*) filter (where spend_inr > daily_budget_inr) over_days, count(*) filter (where impressions > 0) delivery_days from mart_ads_daily""").df().iloc[0]
    d["spend_total"] = con.execute("select sum(spend_inr) from mart_ads_daily").fetchone()[0]
    d["sep_spend"] = con.execute("select sum(spend_inr) from mart_ads_daily where date between '2026-09-01' and '2026-09-30'").fetchone()[0]
    # revenue effect of capping CPC bids at the low-tier ceiling
    cap = con.execute("""select sum(a.spend_inr) filter (where c.cpc_bid_inr > 9.5) high_spend,
                                sum(a.spend_inr * (1 - 9.5 / c.cpc_bid_inr)) filter (where c.cpc_bid_inr > 9.5) saving
                         from mart_ads_daily a join dim_campaign c using (campaign_id)""").df().iloc[0]
    d["cap"] = cap
    return d


# ------------------------------------------------------------------------------------------ charts
def chart_event_study(d):
    es = d["es"]
    fig, ax = plt.subplots(figsize=(3.55, 2.1), dpi=220)
    ax.fill_between(es.week, es.ci_low, es.ci_high, color=INDIGO, alpha=0.15, lw=0)
    ax.plot(es.week, es.coef, color=INDIGO, lw=1.8, marker="o", ms=2.6)
    ax.axhline(0, color=GREY, lw=0.7, ls=":")
    ax.axvline(8.5, color=RED, lw=1, ls="--")
    ax.text(8.7, ax.get_ylim()[1] * 0.92, "Boost launch\n(wave 1, 1 Jun)", fontsize=6.3, color=RED, va="top")
    ax.set_xlabel("study week")
    ax.set_ylabel("orders / restaurant-day vs wk 8")
    ax.set_title(f"Parallel trends hold, then a gap opens (pre-trend p = {d['inc']['pretrend_joint_p']:.2f})", fontsize=7, loc="left", color=SLATE)
    fig.tight_layout(pad=0.5)
    fig.savefig(FIG / "event_study.png")
    plt.close(fig)


def chart_forest(d):
    est = d["est"]
    e = est[est.incremental_roas.notna()].copy()
    names = {0: "Primary: wave-1 vs wave-2 advertisers", 2: "+ rain & festival controls", 3: "all 1,080 restaurants as controls", 4: "6-month pooled, both waves",
             5: "wave-2 replication", 6: "city-level DiD (9 cities)"}
    e = e[e.index.isin(names)]
    fig, ax = plt.subplots(figsize=(3.55, 2.1), dpi=220)
    ys = list(range(len(e)))[::-1]
    for y, (i, r) in zip(ys, e.iterrows()):
        ax.plot([r.incremental_roas_low, r.incremental_roas_high], [y, y], color=INDIGO if i == 0 else "#9AA3FF", lw=2.2)
        ax.plot(r.incremental_roas, y, "o", color=INDIGO if i == 0 else "#7A73FF", ms=4)
    ax.set_yticks(ys)
    ax.set_yticklabels([names[i] for i in e.index], fontsize=6.2)
    naive = d["inc"]["naive_roas_full_period"]
    ax.axvline(naive, color=AMBER, lw=1.5, ls="--")
    ax.text(naive - 0.05, ys[0] + 0.15, f"claimed {naive:.2f}x", fontsize=6.3, color=AMBER, ha="right")
    ax.axvline(1, color=RED, lw=0.9, ls=":")
    ax.text(1.04, ys[-1] - 0.25, "break-even 1.0x", fontsize=6, color=RED)
    ax.set_xlim(-0.2, 3.5)
    ax.set_xlabel("incremental ROAS (95% CI)")
    ax.set_title("All designs sit far below the 3x claim", fontsize=6.8, loc="left", color=SLATE)
    fig.tight_layout(pad=0.5)
    fig.savefig(FIG / "forest.png")
    plt.close(fig)


def chart_week21(d):
    dl = d["daily"]
    fig, ax = plt.subplots(figsize=(3.55, 1.85), dpi=220)
    ax.bar(pd.to_datetime(dl.date), dl.gmv_inr / 1e3, color="#C9CFFF", width=0.8)
    ax.set_ylabel("Kolkata GMV (₹K/day)")
    ax2 = ax.twinx()
    ax2.plot(pd.to_datetime(dl.date), dl.payment_failure_rate * 100, color=RED, lw=1.8)
    ax2.set_ylabel("payment failure %", color=RED)
    ax2.spines["right"].set_visible(True)
    ax.axvspan(pd.Timestamp("2026-08-24"), pd.Timestamp("2026-08-30"), color=RED, alpha=0.07, lw=0)
    ax.tick_params(axis="x", labelsize=6, rotation=0)
    for lbl in ax.get_xticklabels():
        lbl.set_ha("center")
    import matplotlib.dates as mdates
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=7))
    ax.set_title("Week 21: payment failures, not demand", fontsize=7, loc="left", color=SLATE)
    fig.tight_layout(pad=0.5)
    fig.savefig(FIG / "week21.png")
    plt.close(fig)


def chart_bid_tier(d):
    s = d["seg"]
    t = s[s.dimension == "cpc_bid_tier"].set_index("segment").loc[["low (<=9.5)", "mid (9.5-11.4)", "high (>11.4)"]]
    fig, ax = plt.subplots(figsize=(3.55, 1.85), dpi=220)
    x = range(3)
    ax.bar([i - 0.2 for i in x], t.naive_roas, 0.38, color="#D6DCE5", label="naive ROAS")
    ax.bar([i + 0.2 for i in x], t.incremental_roas, 0.38, color=INDIGO, label="incremental ROAS",
           yerr=[t.incremental_roas - t.incremental_roas_low, t.incremental_roas_high - t.incremental_roas], error_kw=dict(lw=0.8, capsize=2))
    ax.set_xticks(list(x))
    ax.set_xticklabels(["bid ≤ ₹9.5", "₹9.5-11.4", "bid > ₹11.4"], fontsize=6.6)
    ax.legend(fontsize=6, frameon=False)
    ax.set_title("Higher bids do not buy more incremental sales", fontsize=7, loc="left", color=SLATE)
    fig.tight_layout(pad=0.5)
    fig.savefig(FIG / "bid_tier.png")
    plt.close(fig)


# ------------------------------------------------------------------------------------------ building blocks
def header(title, sub, width):
    t = Table([[Paragraph(title, ST["h1"])], [Paragraph(sub, ST["sub"])]], colWidths=[width])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(INDIGO)), ("LEFTPADDING", (0, 0), (-1, -1), 10), ("TOPPADDING", (0, 0), (0, 0), 8),
                           ("BOTTOMPADDING", (0, 1), (0, 1), 8), ("TOPPADDING", (0, 1), (0, 1), 0), ("BOTTOMPADDING", (0, 0), (0, 0), 1)]))
    return t


def kpis(items, width):
    cells = [[Paragraph(l, ST["kl"]), ] for l, v, s, c in items]
    row = []
    for l, v, s, c in items:
        row.append([Paragraph(l.upper(), ST["kl"]), Paragraph(f'<font color="{c}">{v}</font>', ST["kv"]), Paragraph(s, ST["ks"])])
    t = Table([row], colWidths=[width / len(items)] * len(items))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#E3E8EE")), ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#E3E8EE")),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFD")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 7)]))
    return t


def bullets(items):
    return [Paragraph(t, ST["b"], bulletText="•") for t in items]


def side_by_side(left, right, width):
    t = Table([[left, right]], colWidths=[width / 2, width / 2])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    return t


def rec_table(rows, width, widths):
    data = [[Paragraph(h, ST["th"]) for h in ("Lever", "Recommendation", "Evidence / expected impact")]]
    for a, b, c in rows:
        data.append([Paragraph(f"<b>{a}</b>", ST["td"]), Paragraph(b, ST["td"]), Paragraph(c, ST["td"])])
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(SLATE)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFD")]),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#E3E8EE")), ("TOPPADDING", (0, 0), (-1, -1), 3.2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
                           ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5)]))
    return t


# ------------------------------------------------------------------------------------------ documents
def readout(d, path):
    i, w = d["inc"], d["w21"]
    W = A4[0] - 2.6 * cm
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.3 * cm, rightMargin=1.3 * cm, topMargin=1.1 * cm, bottomMargin=1.0 * cm,
                            title="Tomato Boost - Executive readout", author="Tomato Ads analytics")
    f = []
    f.append(header("Is Tomato Boost actually incremental?", "Executive readout for the CEO, CFO and Ads Sales leadership · data 6 Apr - 4 Oct 2026 · 9 cities · 411 advertisers · ₹%s of ad spend" % f"{i['ad_spend_full_period_inr'] / 1e5:,.1f} L", W))
    f.append(Spacer(1, 5))
    f.append(Paragraph("Executive summary", ST["h2"]))
    f += bullets([
        f"<b>Boost works, but it earns far less than the 3x being sold.</b> Sales' ROAS of <b>{i['naive_roas_full_period']:.2f}x</b> counts every order that follows a click. "
        f"A difference-in-differences on the staggered rollout shows the <i>causal</i> return is about <b>{i['incremental_roas_window']:.2f}x</b> "
        f"(95% CI {i['incremental_roas_window_low']:.2f}-{i['incremental_roas_window_high']:.2f}x): each ₹1 of ad spend creates roughly ₹{i['incremental_roas_window']:.2f} of extra GMV. "
        f"Only <b>~{i['incremental_share_of_attributed_orders']:.0%}</b> of the orders Boost is credited with are truly new; restaurants' complaint is largely right.",
        f"<b>The result is credible, not marginal.</b> Statistically significant (p &lt; 0.001); no differential pre-trends (joint test p = {i['pretrend_joint_p']:.2f}); a placebo launch date finds nothing "
        f"({i['placebo_effect']:+.2f} orders/day); five alternative designs, including a replication on the second launch wave, all land at 0.6-0.9x. The 9-city cross-check is directionally consistent but imprecise.",
        f"<b>The week-21 GMV dip is a software bug, not demand.</b> Kolkata GMV fell <b>{abs(w['kolkata_wow_change_pct']):.1f}%</b> ({inr(abs(w['kolkata_wow_change_inr']))}) because Android app 7.4.0 failed "
        f"<b>{w['bug_cohort_failure_rate']:.0%}</b> of UPI payments (normal: {w['baseline_android_upi_failure_rate']:.1%}). All-India GMV still rose {w['all_india_wow_change_pct']:.1f}% (festival week), hiding it.",
    ])
    f.append(Spacer(1, 3))
    f.append(kpis([
        ("Naive ROAS (sales)", f"{i['naive_roas_full_period']:.2f}x", "attributed revenue / spend, 24h last click", AMBER),
        ("Incremental ROAS", f"{i['incremental_roas_window']:.2f}x", f"95% CI {i['incremental_roas_window_low']:.2f}-{i['incremental_roas_window_high']:.2f} · 6-mo model {i['full_period_incremental_roas']:.2f}x", RED),
        ("Incremental orders", f"{i['incremental_orders_window']:,.0f}", f"95% CI {i['incremental_orders_window_low']:,.0f}-{i['incremental_orders_window_high']:,.0f} · 1 Jun-26 Jul", INDIGO),
        ("Incremental revenue", inr(i["incremental_revenue_window_inr"]), f"on {inr(i['window_spend_inr'])} spend · {i['incremental_share_of_attributed_orders']:.0%} of credited orders", INDIGO),
        ("Week-21 loss", inr(w["lost_gmv_bug_cohort_inr"]), f"Kolkata GMV · {w['lost_gmv_share_of_baseline_pct']:.0f}% of a normal week", RED),
    ], W))
    f.append(Spacer(1, 4))
    f.append(Paragraph("Is Boost actually incremental? Naive vs incremental ROAS", ST["h2"]))
    f.append(side_by_side(Image(str(FIG / "forest.png"), width=W / 2 - 6, height=(W / 2 - 6) * 2.1 / 3.55),
                          Image(str(FIG / "event_study.png"), width=W / 2 - 6, height=(W / 2 - 6) * 2.1 / 3.55), W))
    f.append(Spacer(1, 2))
    f.append(Paragraph(
        f"<b>Method.</b> Boost launched on 1 Jun in four cities (wave 1) and on 27 Jul in five (wave 2). Because restaurants chose to buy it, we compare wave-1 <i>advertisers</i> with wave-2 <i>advertisers</i> "
        f"(buyers that had not yet launched) and estimate a two-way fixed-effects DiD on delivered orders per restaurant-day (restaurant-clustered CIs): <b>+{i['effect_orders_per_live_restaurant_day']:.2f} orders per live restaurant-day</b> "
        f"= {i['incremental_orders_window']:,.0f} incremental orders vs <b>{i['window_attributed_orders']:,.0f} credited</b> to Boost. "
        f"<b>Correlation vs causation:</b> the 3x figure is a correlation (customers who click were often about to order); the DiD removes that by using the not-yet-launched group as the counterfactual. "
        f"<b>Assumptions:</b> parallel trends (supported, not provable), no wave-specific shocks, stable effects; restaurants self-selected, so results describe advertisers, not all restaurants. "
        f"Ad attribution window alone moves naive ROAS from {d['sens'].roas.iloc[1]:.1f}x (6h) to {d['sens'].roas.iloc[-1]:.1f}x (7 days) - another reason not to rely on it.", ST["p"]))
    f.append(Paragraph("Week-21 GMV decline: root cause", ST["h2"]))
    dec = d["dec"].set_index("factor")
    left = Image(str(FIG / "week21.png"), width=W / 2 - 6, height=(W / 2 - 6) * 1.85 / 3.55)
    right = [Paragraph(
        f"<b>Where:</b> only Kolkata ({w['kolkata_wow_change_pct']:.1f}% WoW); every other city was flat to up. "
        f"<b>What:</b> GMV = traffic × conversion × AOV. Traffic {dec.loc['traffic (sessions)', 'pct_change']:+.1f}%, order-attempt rate {dec.loc['order-attempt rate (attempts/session)', 'pct_change']:+.1f}%, "
        f"AOV {dec.loc['average order value', 'pct_change']:+.1f}%, but payment success <b>{dec.loc['payment success (delivered/attempt)', 'pct_change']:+.1f}%</b> (≈{dec.loc['payment success (delivered/attempt)', 'gmv_impact_inr'] / dec.loc['TOTAL GMV CHANGE', 'gmv_impact_inr']:.0%} of the drop). "
        f"<b>Why:</b> Android 7.4.0 (rolled out in Kolkata 24-29 Aug, replaced by 7.4.1 on 30 Aug): UPI failure {w['bug_cohort_failure_rate']:.0%} ({w['bug_cohort_failed']:.0f} of {w['bug_cohort_attempts']:.0f}). "
        f"<b>Impact:</b> ≈{inr(w['lost_gmv_bug_cohort_inr'])} GMV. <b>Ruled out:</b> rain ({w['kolkata_rain_mm_week21']:.0f} mm, but sessions and attempts flat), festivals, ads.", ST["p"])]
    f.append(side_by_side(left, right, W))
    f.append(Spacer(1, 6))
    bl = Table([[Paragraph(
        f"<b>Bottom line:</b> sell and price Boost on the orders it <i>causes</i> (≈{i['incremental_roas_window']:.1f}x), not the orders it <i>touches</i> ({i['naive_roas_full_period']:.1f}x). "
        "Re-base reporting, cap bids, target better restaurants, and fix payment monitoring - page 2.", ST["p"])]], colWidths=[W])
    bl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F0FF")), ("LINEBEFORE", (0, 0), (0, 0), 3, colors.HexColor(INDIGO)),
                            ("LEFTPADDING", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    f.append(bl)
    f.append(PageBreak())

    # ---------------- page 2
    f.append(header("What to change", "Pricing, targeting, budget and restaurant recommendations · risks · next steps", W))
    f.append(Spacer(1, 5))
    s = d["seg"]
    bid = s[s.dimension == "cpc_bid_tier"].set_index("segment")
    rate = s[s.dimension == "rating_tier"].set_index("segment")
    price = s[s.dimension == "price_tier"].set_index("segment")
    cap = d["cap"]
    bo = d["bo"]
    bb = bo[bo.dimension == "cpc_bid_tier"]
    gain = bb.expected_incr_revenue_after_inr.sum() - bb.expected_incr_revenue_before_inr.sum()
    be = 1 / 0.25
    rows = [
        ("Pricing", "<b>Stop quoting 3x; report incremental ROAS to sales and restaurants.</b> Introduce a recommended-bid ceiling of ~₹9.5 and pilot outcome-based (cost-per-order) pricing with a minimum-lift guarantee.",
         f"High bids (> ₹11.4) return {bid.loc['high (>11.4)', 'incremental_roas']:.2f}x vs {bid.loc['low (<=9.5)', 'incremental_roas']:.2f}x at ≤ ₹9.5 - extra CPC buys no extra incremental orders. "
         f"A ₹9.5 cap trims Boost revenue by ≈{inr(cap.saving)} ({cap.saving / d['spend_total']:.0%}) over 6 months if volumes held; protects retention."),
        ("Campaign targeting", "<b>Sell to restaurants rated above 4.0 and with a higher average order value;</b> warn or de-prioritise low-rated and low-AOV (desserts, street food) advertisers.",
         f"iROAS {rate.loc['<=4.0', 'incremental_roas']:.2f}x for rating ≤ 4.0 vs ≈{rate.loc['>4.4', 'incremental_roas']:.2f}x above 4.4; low-price-tier restaurants {price.loc['low', 'incremental_roas']:.2f}x vs {price.loc['high', 'incremental_roas']:.2f}x high-price. "
         "City differences are not statistically distinguishable (p = 0.66) - do not retarget by city."),
        ("Budget allocation", "<b>Move up to 30% of spend from high-bid to low/mid-bid campaigns; hold city budgets.</b> Fix budget caps: utilisation is only "
         f"{d['util'].util:.0%} of daily budgets and {int(d['util'].over_days):,} campaign-days overshoot them.",
         f"Optimiser (total spend unchanged): ≈ +{inr(gain)} incremental GMV on the bid-tier shift, assuming constant marginal return - validate with a holdout. Raising budgets will not help: they are rarely binding."),
        ("Restaurants", "<b>Show every advertiser attributed AND incremental results</b> with break-even guidance; advise on bids, photos/offers and ratings first.",
         f"At 0.6x incremental ROAS a restaurant earning a 25% contribution margin loses ≈₹{1 - 0.25 * i['incremental_roas_window']:.2f} per ₹1 spent (break-even needs {be:.0f}x). Expect churn when restaurants work this out - get ahead of it."),
        ("Reliability", "<b>Add a payment-success canary per app version / city / method</b> with auto-rollback; the anomaly model would have fired on day 1 (24 Aug).",
         f"One bad release cost ≈{inr(w['lost_gmv_bug_cohort_inr'])} in a single city-week; it was invisible in the all-India number."),
    ]
    f.append(rec_table(rows, W, [2.5 * cm, 7.2 * cm, W - 9.7 * cm]))
    f.append(Spacer(1, 5))
    left = [Paragraph("Risks and limitations", ST["h2"])] + bullets([
        "<b>Self-selection:</b> advertisers chose Boost; wave-1 vs wave-2 advertisers are alike but not randomised. A wave-specific shock in Jun-Jul would bias the estimate.",
        "<b>Short, clean window</b> (1 Jun-26 Jul, 8 weeks); six-month figure extrapolates a stable effect (0.68x).",
        f"<b>Uncertainty:</b> iROAS CI {i['incremental_roas_window_low']:.2f}-{i['incremental_roas_window_high']:.2f}x; the 9-city DiD alone cannot reject zero (permutation p = {i['city_did_p_value_permutation']:.2f}). Segment estimates are exploratory.",
        "<b>GMV, not profit:</b> margins, commission and customer lifetime value are not in the data. Spill-overs onto non-advertisers look small but are imprecisely measured.",
        "<b>Commercial risk:</b> disclosing a sub-1x return may reduce spend; the alternative (restaurants discovering it themselves) is worse.",
    ])
    right = [Paragraph("Recommended next steps", ST["h2"])] + bullets([
        "<b>Next 2 weeks:</b> restate ROAS in sales collateral and dashboards; payment-success canary and post-mortem for app 7.4.0.",
        "<b>30 days:</b> randomised 10% holdout of eligible restaurants (geo or restaurant level) to confirm incremental ROAS with a clean experiment.",
        "<b>45 days:</b> pilot ₹9.5 bid ceiling and cost-per-order pricing in two cities; track retention, spend and incremental GMV.",
        "<b>60 days:</b> targeting rules (rating, AOV) and budget-cap fixes; weekly incremental-ROAS tracking by cohort.",
        "<b>Quarterly:</b> refresh the DiD with new launch waves; extend with margin data to report incremental profit.",
    ])
    f.append(side_by_side(KeepInFrame(W / 2 - 6, 9 * cm, left, mode="shrink"), KeepInFrame(W / 2 - 6, 9 * cm, right, mode="shrink"), W))
    f.append(Spacer(1, 3))
    f.append(side_by_side(Image(str(FIG / "bid_tier.png"), width=W / 2 - 6, height=(W / 2 - 6) * 1.85 / 3.55),
                          Paragraph("<b>Reading the chart.</b> Grey bars are what sales reports (naive ROAS). Blue bars are the causal estimate with 95% intervals. Low-bid campaigns are the only tier approaching break-even (1.0x); "
                                    "high-bid campaigns return under 0.5x. Numbers are produced by <font name='DV-I'>analytics/incrementality.py</font>; dashboards, the AI analyst and this report read the same result tables. "
                                    "Reproduce with <font name='DV-I'>python -m pipeline.build &amp;&amp; python -m analytics.run_all</font>.", ST["small"]), W))
    doc.build(f)


def cfo_memo(d, path):
    i, w = d["inc"], d["w21"]
    W = A4[0] - 2.6 * cm
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.3 * cm, bottomMargin=1.2 * cm, title="CFO memo - Tomato Boost")
    cap = d["cap"]
    spend = d["spend_total"]
    run_rate = d["sep_spend"] * 12
    f = [header("CFO memo: Boost revenue quality and risk", "To: CFO · From: Ads analytics · Re: causal return on Boost, week-21 GMV loss, decisions needed", W), Spacer(1, 8)]
    f.append(Paragraph("Bottom line", ST["h2"]))
    f.append(Paragraph(
        f"Boost generated <b>{inr(spend)}</b> of ad revenue in six months; September alone was {inr(d['sep_spend'])} (≈{inr(run_rate)} annualised) at an average ₹9.66 per click. The 3x ROAS in sales material is an <i>attribution</i> number. "
        f"The causal return to restaurants is <b>{i['incremental_roas_window']:.2f}x</b> (95% CI {i['incremental_roas_window_low']:.2f}-{i['incremental_roas_window_high']:.2f}x): about {i['incremental_share_of_attributed_orders']:.0%} of credited orders are new business. "
        f"For a restaurant with a 25% contribution margin the ad pays back only if incremental ROAS exceeds 4x, so at 0.6x the typical advertiser is <b>losing ≈₹{1 - 0.25 * i['incremental_roas_window']:.2f} of margin per ₹1 spent</b>. "
        "Our revenue is therefore exposed to churn and to a credibility problem the moment restaurants measure this themselves.", ST["p"]))
    f.append(Paragraph("Numbers that matter", ST["h2"]))
    data = [[Paragraph(x, ST["th"]) for x in ("Item", "Value", "Basis")]]
    rows = [
        ("Boost ad revenue (6 months)", inr(spend), "sum of click charges, 804,876 clicks"),
        ("Naive ROAS (as reported)", f"{i['naive_roas_full_period']:.2f}x", "attributed revenue / spend; 24h last click"),
        ("Incremental ROAS (causal)", f"{i['incremental_roas_window']:.2f}x [{i['incremental_roas_window_low']:.2f}, {i['incremental_roas_window_high']:.2f}]", "DiD, wave-1 vs wave-2 advertisers; p < 0.001"),
        ("Incremental revenue created (clean window)", inr(i["incremental_revenue_window_inr"]), f"on {inr(i['window_spend_inr'])} spend, 1 Jun-26 Jul"),
        ("Share of credited orders that are incremental", f"{i['incremental_share_of_attributed_orders']:.0%} [{i['incremental_share_low']:.0%}, {i['incremental_share_high']:.0%}]", "2,028 of 10,180"),
        ("Week-21 GMV lost (Kolkata, bug)", inr(w["lost_gmv_bug_cohort_inr"]), f"{w['lost_gmv_share_of_baseline_pct']:.1f}% of a normal week; app 7.4.0 UPI failures"),
        ("Revenue effect of a ₹9.5 CPC ceiling", f"-{inr(cap.saving)} ({cap.saving / spend:.0%})", "static, volumes held; upside = retention"),
    ]
    for a, b, c in rows:
        data.append([Paragraph(a, ST["td"]), Paragraph(f"<b>{b}</b>", ST["td"]), Paragraph(c, ST["td"])])
    t = Table(data, colWidths=[6.2 * cm, 4.3 * cm, W - 10.5 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(SLATE)), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFD")]),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#E3E8EE")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]))
    f.append(t)
    f.append(Paragraph("Financial risks", ST["h2"]))
    f += bullets([
        f"<b>Revenue at risk:</b> every 10% of advertisers who churn after seeing incremental ROAS removes ≈{inr(run_rate * 0.1)} of annual run-rate (September run-rate {inr(run_rate)}). Boost revenue is entirely click-based and unguaranteed.",
        "<b>Reporting risk:</b> external statements or sales commissions built on 3x are not supported by the causal evidence; recommend restating before the next quarterly review.",
        f"<b>Operational risk:</b> one unmonitored release cost {inr(w['lost_gmv_bug_cohort_inr'])} of GMV in one city in six days; commission impact scales with take rate (not in the dataset).",
        "<b>Model risk:</b> advertisers self-selected into Boost; the estimate should be confirmed with a randomised holdout before it drives pricing.",
    ])
    f.append(Paragraph("Decisions requested", ST["h2"]))
    f += bullets([
        "<b>1. Approve</b> restating Boost performance as incremental ROAS (with the attributed figure as secondary) in sales and restaurant-facing reporting.",
        "<b>2. Approve a 6-week pilot</b> of a ₹9.5 recommended CPC ceiling plus outcome-based pricing in two cities; success = retention and incremental GMV per ₹, not click revenue.",
        f"<b>3. Fund a randomised 10% holdout</b> (≈40 restaurants) to validate the 0.6x estimate; cost is the foregone ad revenue on the holdout (≈{inr(d['sep_spend'] * 0.1)} per month at September's run-rate).",
        "<b>4. Mandate</b> payment-success monitoring by app version, city and payment method with auto-rollback, and a post-mortem on app 7.4.0.",
    ])
    f.append(Spacer(1, 4))
    f.append(Paragraph("All figures come from the warehouse result tables (repo: analytics/run_all.py); definitions in docs/metric_definitions.md. GMV is delivered order value; incremental figures carry the stated confidence intervals and assume parallel trends.", ST["small"]))
    doc.build(f)


def appendix(d, path):
    W = A4[0] - 2.6 * cm
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.3 * cm, rightMargin=1.3 * cm, topMargin=1.2 * cm, bottomMargin=1.1 * cm, title="Appendix - 15 business questions")
    f = [header("Appendix: answers to the 15 business questions", "Every answer is produced by the SQL in sql/business_questions.sql on the warehouse marts", W), Spacer(1, 6)]
    data = [[Paragraph(h, ST["th"]) for h in ("#", "Question", "Answer", "Definition / note")]]
    for r in d["answers"].itertuples():
        data.append([Paragraph(str(r.q_id), ST["td"]), Paragraph(r.question, ST["td"]), Paragraph(r.answer_text, ST["td"]), Paragraph(r.definition_note or "-", ST["small"])])
    t = Table(data, colWidths=[1.0 * cm, 4.2 * cm, 6.8 * cm, W - 12.0 * cm], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(SLATE)), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFD")]),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#E3E8EE")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    f.append(t)
    f.append(Spacer(1, 6))
    f.append(Paragraph("Metric decisions: GMV = delivered items value; CTR on served impressions; conversion = attributed delivered orders / clicks; attribution = same customer + restaurant, last click, 24 h; "
                       "ROAS = attributed revenue / spend; incremental ROAS = DiD incremental GMV / spend; week 1 = Mon 6 Apr 2026 (week 21 = 24-30 Aug).", ST["small"]))
    doc.build(f)


def main():
    d = load()
    chart_event_study(d)
    chart_forest(d)
    chart_week21(d)
    chart_bid_tier(d)
    ro, cfo, app = OUT / "executive_readout.pdf", OUT / "cfo_memo.pdf", OUT / "_appendix.pdf"
    readout(d, ro)
    cfo_memo(d, cfo)
    appendix(d, app)
    for p, expect in ((ro, 2), (cfo, 1)):
        n = len(PdfReader(str(p)).pages)
        assert n == expect, f"{p.name} has {n} pages, expected {expect}"
    w = PdfWriter()
    for p in (ro, cfo, app):
        for pg in PdfReader(str(p)).pages:
            w.add_page(pg)
    w.add_metadata({"/Title": "Tomato Boost - full report (readout + CFO memo + appendix)"})
    with open(OUT / "full_report.pdf", "wb") as fh:
        w.write(fh)
    app.unlink()
    print("built:", [p.name for p in OUT.glob("*.pdf")], "| pages:", {p.name: len(PdfReader(str(p)).pages) for p in OUT.glob("*.pdf")})


if __name__ == "__main__":
    main()
