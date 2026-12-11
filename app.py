import datetime
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

# Page configuration (sidebar starts collapsed)
st.set_page_config(
    page_title="Metal Market & Conversion Intelligence",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Mobile-friendly styling with compact metric font
st.markdown(
    """
    <style>
        .block-container {
            padding-top: 1.15rem;
            padding-bottom: 2rem;
            padding-left: 1rem;
            padding-right: 1rem;
        }
        [data-testid="stMetricValue"] {
            font-size: clamp(0.95rem, 2.4vw, 1.25rem) !important;
        }
        [data-testid="stMetricDelta"] {
            font-size: 0.78rem !important;
        }
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.45rem;
            flex-wrap: wrap;
        }
        .stTabs [data-baseweb="tab"] {
            padding: 0.5rem 0.75rem;
            font-size: 0.9rem;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("📈 Copper & Aluminum Market Intelligence")
st.caption(
    "Market trends, base + conversion premium charts, regional premiums, and live news sentiment"
)

# HG=F trades in USD/lb; multiply by 2204.62262 to convert to USD per metric ton ($/MT)
LBS_PER_METRIC_TON = 2204.62262

# Benchmark conversion premium midpoints ($/MT) by commodity, region, and product form
CONVERSION_PREMIUM_CONFIG = {
    "Copper": {
        "Smooth / Plain Copper Tubes": {
            "EU": 1150.0,
            "America": 950.0,
            "range_EU": "$950 – $1,350",
            "range_America": "$750 – $1,150",
        },
        "Inner-Grooved / Precision Tubes": {
            "EU": 1475.0,
            "America": 1225.0,
            "range_EU": "$1,250 – $1,700",
            "range_America": "$1,000 – $1,450",
        },
    },
    "Aluminum": {
        "Heat Exchanger Fin Stock / Strip": {
            "EU": 875.0,
            "America": 800.0,
            "range_EU": "$700 – $1,050",
            "range_America": "$650 – $950",
        },
        "Microchannel / Extruded Profiles": {
            "EU": 1775.0,
            "America": 1600.0,
            "range_EU": "$1,450 – $2,100",
            "range_America": "$1,300 – $1,900",
        },
    },
}


def auto_sampling_interval(days_span: int) -> str:
  """Use daily bars up to ~400 days (so 1Y defaults to 1d), weekly up to ~5Y, monthly beyond."""
  if days_span <= 400:
    return "1d"
  elif days_span <= 1850:
    return "1wk"
  return "1mo"


@st.cache_data(ttl=900)
def fetch_price_history_mt(
    commodity_name: str,
    ticker: str,
    start_d: datetime.date,
    end_d: datetime.date,
    interval: str,
):
  try:
    df = yf.download(
        ticker,
        start=start_d.isoformat(),
        end=(end_d + datetime.timedelta(days=1)).isoformat(),
        interval=interval,
        progress=False,
        auto_adjust=True,
    )
    if df is None or df.empty:
      return None
    if isinstance(df.columns, pd.MultiIndex):
      df.columns = df.columns.get_level_values(0)
    if "Close" not in df.columns:
      return None
    df = df[["Close"]].dropna()
    if df.empty:
      return None

    # Convert Copper ($/lb) to $/MT so all charts use $/MT consistently
    if commodity_name == "Copper":
      df["Close"] = df["Close"] * LBS_PER_METRIC_TON

    return df
  except Exception:
    return None


@st.cache_data(ttl=1800)
def fetch_commodity_news(query: str, max_items: int = 6):
  encoded_q = urllib.parse.quote(query)
  url = (
      f"https://news.google.com/rss/search?q={encoded_q}&hl=en-US&gl=US&ceid=US:en"
  )
  req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
  with urllib.request.urlopen(req, timeout=10) as resp:
    xml_data = resp.read()

  root = ET.fromstring(xml_data)
  items = []
  for item in root.findall(".//item")[:max_items]:
    title_el = item.find("title")
    link_el = item.find("link")
    pub_el = item.find("pubDate")
    source_el = item.find("source")

    raw_title = (
        title_el.text.strip()
        if title_el is not None and title_el.text
        else ""
    )
    source = (
        source_el.text.strip()
        if source_el is not None and source_el.text
        else "News"
    )
    if raw_title.endswith(f" - {source}"):
      clean_title = raw_title[: -(len(source) + 3)].strip()
    else:
      clean_title = raw_title

    link = link_el.text.strip() if link_el is not None and link_el.text else ""
    pub_date = (
        pub_el.text.strip() if pub_el is not None and pub_el.text else ""
    )

    if clean_title:
      items.append(
          {
              "title": clean_title,
              "source": source,
              "published": pub_date,
              "link": link,
          }
      )
  return items


@st.cache_data(ttl=2592000)  # Cached ~30 days for monthly news-based refresh
def fetch_monthly_premium_news(query: str, max_items: int = 5):
  return fetch_commodity_news(query, max_items=max_items)


def compute_monthly_news_delta(items: list[dict]) -> tuple[int, str]:
  """Estimate a modest monthly adjustment ($/MT) from news keywords."""
  up_words = {
      "surge", "surges", "rally", "rallies", "rise", "rises", "higher", "record",
      "shortage", "deficit", "tight", "squeeze", "tariff", "tariffs", "duty",
      "power", "energy", "premium", "premiums",
  }
  down_words = {
      "fall", "falls", "drop", "drops", "slump", "plunge", "lower", "weak",
      "surplus", "glut", "eases", "easing", "calm", "discount",
  }
  score = 0
  for art in items:
    tokens = {
        w.strip(".,:;!?()\"'“”‘’[]").lower() for w in art["title"].split()
    }
    score += len(tokens & up_words) - len(tokens & down_words)

  shift = max(-120, min(120, score * 25))
  if shift > 0:
    direction = f"+${shift}/MT upward news pressure"
  elif shift < 0:
    direction = f"-${abs(shift)}/MT downward news pressure"
  else:
    direction = "$0/MT neutral news signal"
  return shift, direction


def analyze_sentiment_and_brief(commodity: str, items: list[dict]):
  """Plain-language explanation with clear causes and practical meaning."""
  positive_words = {
      "surge", "surges", "rally", "rallies", "gain", "gains", "rise", "rises",
      "high", "record", "shortage", "deficit", "tight", "squeeze", "demand",
      "rebound", "bullish", "strong", "boost", "climbs", "jumps",
  }
  negative_words = {
      "fall", "falls", "drop", "drops", "slump", "plunge", "sink", "sinks",
      "low", "weak", "slowdown", "surplus", "glut", "bearish", "loss", "losses",
      "concerns", "fears", "tariff", "tariffs", "drag", "slides", "weighs",
  }
  plain_causes = [
      (
          {"inventory", "inventories", "stock", "stocks", "warehouse", "lme", "comex", "shfe"},
          "• **Available metal in warehouses:** When metal stored in exchange warehouses drops or moves unevenly between regions, buyers can face tighter immediate availability.",
      ),
      (
          {"tariff", "tariffs", "duty", "duties", "trade", "import", "imports", "export", "exports"},
          "• **Import taxes and trade rules:** New or expected tariffs and shipping rules can make foreign metal more expensive and change where companies buy from.",
      ),
      (
          {"supply", "mine", "mining", "smelter", "smelters", "output", "production", "deficit", "shortage", "disruption"},
          "• **Mines and processing plants:** Strikes, breakdowns, power limits, or lower factory output reduce how much metal reaches the market.",
      ),
      (
          {"demand", "china", "industrial", "manufacturing", "economy", "economic", "growth", "fed", "rate", "rates", "dollar"},
          "• **Factory activity and economy:** Stronger or weaker industrial production—especially in major buyers like China, the US, and Europe—and borrowing costs influence how much metal companies order.",
      ),
  ]

  if not items:
    return (
        "Neutral / No News",
        0,
        f"There are no recent news headlines for **{commodity}** right now, so we cannot see what is driving attention today. Try clicking the button again later.",
    )

  score = 0
  matched = []
  for art in items:
    tokens = {
        w.strip(".,:;!?()\"'“”‘’[]").lower() for w in art["title"].split()
    }
    score += len(tokens & positive_words) - len(tokens & negative_words)
    for kw_set, desc in plain_causes:
      if (tokens & kw_set) and desc not in matched:
        matched.append(desc)

  if score > 1:
    label = "Positive (Upward Tone)"
    meaning = (
        f"In simple terms, recent news about **{commodity}** points mostly to **higher prices or stronger demand**. "
        "Headlines are talking more about tight supply, strong buying, or prices moving up."
    )
  elif score < -1:
    label = "Negative (Downward Tone)"
    meaning = (
        f"In simple terms, recent news about **{commodity}** points mostly to **softer demand or downward price pressure**. "
        "Headlines are talking more about slower activity, plentiful supply, or prices pulling back."
    )
  else:
    label = "Mixed (Unclear Direction)"
    meaning = (
        f"In simple terms, recent news about **{commodity}** is **mixed**: some articles point to higher prices or strong demand, "
        "while others point to caution, higher costs, or slower growth. There is no single clear direction yet."
    )

  if not matched:
    matched = [
        "• **Everyday price moves:** Most recent headlines are simply reporting daily price ups and downs rather than one major event."
    ]

  causes_text = "\n".join(matched)
  example_line = f'**Example headline:** "{items[0]["title"]}" ({items[0]["source"]}).'
  full_text = (
      f"{meaning}\n\n"
      f"**Why this is happening (based on the headlines):**\n{causes_text}\n\n"
      f"**What this means for you:** It helps you quickly spot whether the news mood around {commodity} is supportive, cautious, or split before reading the individual stories below.\n\n"
      f"{example_line}"
  )
  return label, score, full_text


def render_commodity_block(
    commodity_name: str,
    ticker: str,
    start_d: datetime.date,
    end_d: datetime.date,
    interval: str,
    range_label: str,
):
  st.markdown(f"### {commodity_name} ({ticker} — $/MT)")
  df_hist = fetch_price_history_mt(
      commodity_name, ticker, start_d, end_d, interval
  )

  if df_hist is not None and len(df_hist) >= 2:
    latest_val = float(df_hist["Close"].iloc[-1])
    prev_val = float(df_hist["Close"].iloc[-2])
    first_val = float(df_hist["Close"].iloc[0])
    step_delta = latest_val - prev_val
    period_pct = (
        ((latest_val - first_val) / first_val) * 100 if first_val else 0.0
    )
    max_y = float(df_hist["Close"].max()) * 1.1

    m_left, m_right = st.columns(2)
    m_left.metric(
        label="Latest Quote ($/MT)",
        value=f"${latest_val:,.2f}",
        delta=f"{step_delta:+,.2f}",
    )
    m_right.metric(
        label=f"Period Return ({range_label})",
        value=f"{period_pct:+.2f}%",
    )

    fig = px.line(
        df_hist,
        x=df_hist.index,
        y="Close",
        title=f"{commodity_name} Price Trend ($/MT — {range_label})",
        labels={"index": "Date", "Close": "Price (USD / MT)"},
    )
    fig.update_yaxes(range=[0, max_y], rangemode="tozero")
    fig.update_layout(
        margin=dict(l=10, r=10, t=45, b=10),
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True)
  else:
    st.error(
        f"Live market data for {commodity_name} ({ticker}) could not be retrieved "
        f"for {range_label}. Try another start/end date or sampling interval."
    )


def render_combined_premium_chart(
    commodity_name: str,
    ticker: str,
    premium_val: float,
    region_label: str,
    product_label: str,
    start_d: datetime.date,
    end_d: datetime.date,
    interval: str,
):
  st.markdown(
      f"### {commodity_name} — Base + Conversion Premium ({region_label}, $/MT)"
  )
  st.caption(
      f"Product: **{product_label}** | Conversion Premium added to each point: **+${premium_val:,.0f} / MT** "
      "(kept constant across the chart period as a reference conversion add-on)."
  )

  df_hist = fetch_price_history_mt(
      commodity_name, ticker, start_d, end_d, interval
  )
  if df_hist is not None and len(df_hist) >= 2:
    df_comb = df_hist.copy()
    df_comb["Base Price ($/MT)"] = df_comb["Close"]
    df_comb["Price + Conversion Premium ($/MT)"] = (
        df_comb["Close"] + premium_val
    )

    latest_comb = float(df_comb["Price + Conversion Premium ($/MT)"].iloc[-1])
    prev_comb = float(df_comb["Price + Conversion Premium ($/MT)"].iloc[-2])
    first_comb = float(df_comb["Price + Conversion Premium ($/MT)"].iloc[0])
    comb_delta = latest_comb - prev_comb
    comb_pct = (
        ((latest_comb - first_comb) / first_comb) * 100 if first_comb else 0.0
    )
    max_y = float(df_comb["Price + Conversion Premium ($/MT)"].max()) * 1.1

    c_l, c_r = st.columns(2)
    c_l.metric(
        label="Latest Base + Premium ($/MT)",
        value=f"${latest_comb:,.2f}",
        delta=f"{comb_delta:+,.2f}",
    )
    c_r.metric(
        label="Period Change (Base + Premium)",
        value=f"{comb_pct:+.2f}%",
    )

    fig = px.line(
        df_comb,
        x=df_comb.index,
        y=["Price + Conversion Premium ($/MT)", "Base Price ($/MT)"],
        title=f"{commodity_name}: Base vs. Base + Conversion Premium ({region_label})",
        labels={"index": "Date", "value": "USD / MT", "variable": "Series"},
    )
    fig.update_yaxes(range=[0, max_y], rangemode="tozero")
    fig.update_layout(
        margin=dict(l=10, r=10, t=45, b=10),
        hovermode="x unified",
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0
        ),
    )
    st.plotly_chart(fig, use_container_width=True)
  else:
    st.error(
        f"Live market data for {commodity_name} ({ticker}) could not be retrieved "
        f"for {start_d.isoformat()} to {end_d.isoformat()}."
    )


# Main Tabs
tab_market, tab_combined, tab_premiums, tab_sentiment = st.tabs(
    [
        "📊 Market & Real Trend",
        "➕ Price + Conversion Premium",
        "🏭 Conversion Premiums",
        "📰 Sentiment & Market News",
    ]
)

today = datetime.date.today()
if "mkt_start_dt" not in st.session_state:
  st.session_state.mkt_start_dt = today - datetime.timedelta(days=365)
if "mkt_end_dt" not in st.session_state:
  st.session_state.mkt_end_dt = today


def _apply_preset_range(days_back: int):
  st.session_state.mkt_end_dt = datetime.date.today()
  st.session_state.mkt_start_dt = datetime.date.today() - datetime.timedelta(
      days=days_back
  )


# -------------------------------------------------------------------------
# TAB 1: MARKET & REAL TREND (Start & End date pickers + Sampling Frequency)
# -------------------------------------------------------------------------
with tab_market:
  st.markdown("**Quick Presets (optional):**")
  p1, p2, p3, p4 = st.columns(4)
  if p1.button("1M", key="preset_1m", use_container_width=True):
    _apply_preset_range(30)
    st.rerun()
  if p2.button("3M", key="preset_3m", use_container_width=True):
    _apply_preset_range(90)
    st.rerun()
  if p3.button("6M", key="preset_6m", use_container_width=True):
    _apply_preset_range(180)
    st.rerun()
  if p4.button("1Y", key="preset_1y", use_container_width=True):
    _apply_preset_range(365)
    st.rerun()

  d_col1, d_col2 = st.columns(2)
  with d_col1:
    start_date = st.date_input(
        "Start Date",
        value=st.session_state.mkt_start_dt,
        max_value=today,
        key="mkt_start_input",
    )
  with d_col2:
    end_date = st.date_input(
        "End Date",
        value=max(st.session_state.mkt_end_dt, start_date),
        min_value=start_date,
        max_value=today,
        key="mkt_end_input",
    )

  st.session_state.mkt_start_dt = start_date
  st.session_state.mkt_end_dt = end_date

  span_days = max((end_date - start_date).days, 1)
  default_freq = auto_sampling_interval(span_days)
  freq_options = ["1d", "1wk", "1mo"]

  sampling_interval = st.selectbox(
      "Sampling Frequency",
      freq_options,
      index=freq_options.index(default_freq),
      key="mkt_sampling_freq",
  )

  range_label = f"{start_date.isoformat()} → {end_date.isoformat()}"

  render_commodity_block(
      "Copper", "HG=F", start_date, end_date, sampling_interval, range_label
  )
  st.divider()
  render_commodity_block(
      "Aluminum", "ALI=F", start_date, end_date, sampling_interval, range_label
  )

# -------------------------------------------------------------------------
# TAB 2: PRICE + CONVERSION PREMIUM (Two charts: Copper and Aluminum)
# -------------------------------------------------------------------------
with tab_combined:
  st.subheader("Commodity Price + Conversion Premium ($/MT)")
  st.markdown(
      "Each chart adds the selected **Conversion Premium** to the commodity market price over your chosen **Start Date** and **End Date**."
  )

  comb_c1, comb_c2, comb_c3, comb_c4 = st.columns(4)
  with comb_c1:
    comb_region = st.selectbox(
        "Region", ["EU", "America"], key="comb_region_sel"
    )
  with comb_c2:
    comb_start = st.date_input(
        "Start Date",
        value=st.session_state.mkt_start_dt,
        max_value=today,
        key="comb_start_input",
    )
  with comb_c3:
    comb_end = st.date_input(
        "End Date",
        value=max(st.session_state.mkt_end_dt, comb_start),
        min_value=comb_start,
        max_value=today,
        key="comb_end_input",
    )
  with comb_c4:
    comb_span_days = max((comb_end - comb_start).days, 1)
    comb_default_freq = auto_sampling_interval(comb_span_days)
    comb_interval = st.selectbox(
        "Sampling Frequency",
        ["1d", "1wk", "1mo"],
        index=["1d", "1wk", "1mo"].index(comb_default_freq),
        key="comb_sampling_freq",
    )

  p_sel1, p_sel2 = st.columns(2)
  with p_sel1:
    cu_product = st.selectbox(
        "Copper Product Form",
        list(CONVERSION_PREMIUM_CONFIG["Copper"].keys()),
        key="comb_cu_prod",
    )
  with p_sel2:
    al_product = st.selectbox(
        "Aluminum Product Form",
        list(CONVERSION_PREMIUM_CONFIG["Aluminum"].keys()),
        key="comb_al_prod",
    )

  cu_prem_val = CONVERSION_PREMIUM_CONFIG["Copper"][cu_product][comb_region]
  al_prem_val = CONVERSION_PREMIUM_CONFIG["Aluminum"][al_product][comb_region]

  render_combined_premium_chart(
      "Copper",
      "HG=F",
      cu_prem_val,
      comb_region,
      cu_product,
      comb_start,
      comb_end,
      comb_interval,
  )
  st.divider()
  render_combined_premium_chart(
      "Aluminum",
      "ALI=F",
      al_prem_val,
      comb_region,
      al_product,
      comb_start,
      comb_end,
      comb_interval,
  )

# -------------------------------------------------------------------------
# TAB 3: CONVERSION PREMIUMS (EU vs America + Monthly News Estimate)
# -------------------------------------------------------------------------
with tab_premiums:
  st.subheader("Regional Conversion Premiums & Volume-Ranked Suppliers")
  st.markdown(
      "Conversion premiums cover fabrication, rolling, extrusion, energy, and compliance costs "
      "on top of base metal prices, differing between **EU** and **America**."
  )

  cu_m_news = fetch_monthly_premium_news(
      "copper premium LME tariff energy Europe US", max_items=4
  )
  al_m_news = fetch_monthly_premium_news(
      "aluminum premium LME Midwest tariff energy", max_items=4
  )
  cu_shift, cu_shift_desc = compute_monthly_news_delta(cu_m_news)
  al_shift, al_shift_desc = compute_monthly_news_delta(al_m_news)

  st.info(
      f"**Monthly News-Based Estimate (refreshed every ~30 days):** "
      f"Copper adjustment: **{cu_shift_desc}** | Aluminum adjustment: **{al_shift_desc}**. "
      "Because fabrication premiums are not published as a single live public tick, "
      "this adjustment is an approximate monthly indicator derived from news keywords."
  )

  def adjust_range(rng_str: str, shift: int) -> str:
    parts = rng_str.replace("$", "").replace(",", "").split("–")
    low_v = max(0, int(parts[0].strip()) + shift)
    high_v = max(low_v + 50, int(parts[1].strip()) + shift)
    return f"${low_v:,} – ${high_v:,} (base {rng_str})"

  st.markdown("### 1. Conversion Premium Benchmarks: EU vs. America (USD / MT)")
  premium_comparison = pd.DataFrame(
      [
          {
              "Commodity": "Copper",
              "Product Form": "Smooth / Plain Copper Tubes",
              "EU Monthly News-Adjusted ($/MT)": adjust_range("$950 – $1,350", cu_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range("$750 – $1,150", cu_shift),
              "Key Regional Drivers": "EU power/labor & compliance vs. US/Mexico scale & USMCA logistics",
          },
          {
              "Commodity": "Copper",
              "Product Form": "Inner-Grooved / Precision Tubes",
              "EU Monthly News-Adjusted ($/MT)": adjust_range("$1,250 – $1,700", cu_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range("$1,000 – $1,450", cu_shift),
              "Key Regional Drivers": "Tighter tolerances & rifling throughput; Mexico/US scale vs. EU specialty mills",
          },
          {
              "Commodity": "Aluminum",
              "Product Form": "Heat Exchanger Fin Stock / Strip",
              "EU Monthly News-Adjusted ($/MT)": adjust_range("$700 – $1,050", al_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range("$650 – $950", al_shift),
              "Key Regional Drivers": "EU rolling/coating & energy costs vs. North American Midwest premium & mill supply",
          },
          {
              "Commodity": "Aluminum",
              "Product Form": "Microchannel / Extruded Profiles",
              "EU Monthly News-Adjusted ($/MT)": adjust_range("$1,450 – $2,100", al_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range("$1,300 – $1,900", al_shift),
              "Key Regional Drivers": "Die/extrusion complexity, alloy mix, and regional supply-demand balance",
          },
      ]
  )
  st.dataframe(premium_comparison, use_container_width=True, hide_index=True)

  with st.expander("View Monthly News Headlines Used for Adjustment"):
    c_n1, c_n2 = st.columns(2)
    with c_n1:
      st.markdown("**Copper News (Monthly Cache)**")
      for a in cu_m_news:
        st.markdown(f"- [{a['title']}]({a['link']}) ({a['source']})")
    with c_n2:
      st.markdown("**Aluminum News (Monthly Cache)**")
      for a in al_m_news:
        st.markdown(f"- [{a['title']}]({a['link']}) ({a['source']})")

  st.markdown("### 2. Major Copper Tube & Fabrication Suppliers (By Volume / Relevance)")
  copper_suppliers = pd.DataFrame(
      [
          {"Rank": 1, "Supplier": "Golden Dragon / Hailiang Group", "Primary Hubs": "China, Mexico, Global", "Focus": "High-volume precision & AC/refrigeration copper tubes"},
          {"Rank": 2, "Supplier": "Wieland Group", "Primary Hubs": "Germany, Europe, USA", "Focus": "Industrial & HVAC copper tubes, engineered copper products"},
          {"Rank": 3, "Supplier": "Mueller Industries", "Primary Hubs": "USA, Mexico, UK", "Focus": "North American plumbing, HVAC, and industrial copper tube"},
          {"Rank": 4, "Supplier": "KME Group", "Primary Hubs": "Germany, Italy, Europe", "Focus": "European copper & copper-alloy tubes and rolled products"},
          {"Rank": 5, "Supplier": "Luvata", "Primary Hubs": "Europe, Asia, Americas", "Focus": "Specialized copper and copper-alloy heat transfer tubes"},
      ]
  )
  st.dataframe(copper_suppliers, use_container_width=True, hide_index=True)

  st.markdown("### 3. Major Aluminum Coil, Fin Stock & Rolled Suppliers (By Volume / Relevance)")
  aluminum_suppliers = pd.DataFrame(
      [
          {"Rank": 1, "Supplier": "Novelis", "Primary Hubs": "North America, Europe, Asia, South America", "Focus": "Large-scale rolled aluminum sheet & coil, high recycled content"},
          {"Rank": 2, "Supplier": "China Hongqiao / China Aluminum (Chalco)", "Primary Hubs": "China, Global", "Focus": "Massive upstream smelting & downstream rolled aluminum volume"},
          {"Rank": 3, "Supplier": "Gränges", "Primary Hubs": "Europe, Americas, Asia", "Focus": "Rolled aluminum for heat exchangers, fin stock & cladding"},
          {"Rank": 4, "Supplier": "Constellium", "Primary Hubs": "Europe, North America", "Focus": "High-value rolled & extruded aluminum products"},
          {"Rank": 5, "Supplier": "Norsk Hydro", "Primary Hubs": "Europe, Americas", "Focus": "Primary aluminum, extrusions, and low-carbon metal solutions"},
      ]
  )
  st.dataframe(aluminum_suppliers, use_container_width=True, hide_index=True)

# -------------------------------------------------------------------------
# TAB 4: SENTIMENT & MARKET NEWS (Plain, detailed explanation + links)
# -------------------------------------------------------------------------
with tab_sentiment:
  st.subheader("Commodity Sentiment & Live Market News")
  st.markdown(
      "Click the button below to fetch recent headlines for **Copper** and **Aluminum**, "
      "read a simple explanation of what is happening and why, and open the source articles."
  )

  fetch_btn = st.button(
      "🔍 Fetch Copper & Aluminum Sentiment & News",
      type="primary",
      use_container_width=True,
  )

  if fetch_btn:
    with st.spinner("Fetching live market news for Copper and Aluminum..."):
      copper_news = fetch_commodity_news(
          "copper market price LME COMEX", max_items=5
      )
      aluminum_news = fetch_commodity_news(
          "aluminum market price LME premium", max_items=5
      )

    col_cu, col_al = st.columns(2)

    with col_cu:
      st.markdown("### Copper")
      cu_sentiment, cu_score, cu_brief = analyze_sentiment_and_brief(
          "Copper", copper_news
      )
      st.metric("Headline Sentiment", cu_sentiment, f"Score: {cu_score:+d}")
      st.info(cu_brief)
      if copper_news:
        for art in copper_news:
          pub_str = f" — *{art['published']}*" if art["published"] else ""
          if art["link"]:
            st.markdown(
                f"- [{art['title']}]({art['link']}) ({art['source']}){pub_str}"
            )
          else:
            st.markdown(f"- {art['title']} ({art['source']}){pub_str}")
      else:
        st.caption("No live copper headlines returned right now.")

    with col_al:
      st.markdown("### Aluminum")
      al_sentiment, al_score, al_brief = analyze_sentiment_and_brief(
          "Aluminum", aluminum_news
      )
      st.metric("Headline Sentiment", al_sentiment, f"Score: {al_score:+d}")
      st.info(al_brief)
      if aluminum_news:
        for art in aluminum_news:
          pub_str = f" — *{art['published']}*" if art["published"] else ""
          if art["link"]:
            st.markdown(
                f"- [{art['title']}]({art['link']}) ({art['source']}){pub_str}"
            )
          else:
            st.markdown(f"- {art['title']} ({art['source']}){pub_str}")
      else:
        st.caption("No live aluminum headlines returned right now.")
