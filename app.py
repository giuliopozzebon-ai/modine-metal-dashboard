import datetime
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

st.set_page_config(
    page_title="Metal Market & Conversion Intelligence",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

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

LBS_PER_METRIC_TON = 2204.62262

CONVERSION_PREMIUM_CONFIG = {
    "Copper": {
        "Smooth / Plain Copper Tubes": {"EU": 1150.0, "America": 950.0},
        "Inner-Grooved / Precision Tubes": {"EU": 1475.0, "America": 1225.0},
    },
    "Aluminum": {
        "Heat Exchanger Fin Stock / Strip": {"EU": 875.0, "America": 800.0},
        "Microchannel / Extruded Profiles": {"EU": 1775.0, "America": 1600.0},
    },
}


def auto_sampling_interval(days_span: int) -> str:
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
      if "Close" in df.columns.get_level_values(0):
        close_col = df["Close"]
        s = close_col.iloc[:, 0] if isinstance(close_col, pd.DataFrame) else close_col
      else:
        return None
    else:
      if "Close" not in df.columns:
        return None
      s = df["Close"]

    out = pd.DataFrame({"Close": pd.to_numeric(s, errors="coerce")}).dropna()
    if out.empty:
      return None

    if commodity_name == "Copper":
      out["Close"] = out["Close"] * LBS_PER_METRIC_TON

    return out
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
    clean_title = (
        raw_title[: -(len(source) + 3)].strip()
        if raw_title.endswith(f" - {source}")
        else raw_title
    )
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


@st.cache_data(ttl=2592000)
def fetch_monthly_premium_news(query: str, max_items: int = 5):
  return fetch_commodity_news(query, max_items=max_items)


def compute_monthly_news_delta(items: list[dict]) -> tuple[int, str]:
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
  bullish_words = {
      "surge", "surges", "rally", "rallies", "gain", "gains", "rise", "rises",
      "high", "record", "shortage", "deficit", "tight", "squeeze", "demand",
      "rebound", "bullish", "strong", "boost", "climbs", "jumps",
  }
  bearish_words = {
      "fall", "falls", "drop", "drops", "slump", "plunge", "sink", "sinks",
      "low", "weak", "slowdown", "surplus", "glut", "bearish", "loss", "losses",
      "concerns", "fears", "tariff", "tariffs", "drag", "slides", "weighs",
  }
  plain_causes = [
      (
          {"inventory", "inventories", "stock", "stocks", "warehouse", "lme", "comex", "shfe"},
          "• **Available metal in warehouses:** Changes in exchange warehouse stocks affect near-term availability.",
      ),
      (
          {"tariff", "tariffs", "duty", "duties", "trade", "import", "imports", "export", "exports"},
          "• **Import taxes and trade rules:** Tariffs and trade flows shift regional pricing and sourcing.",
      ),
      (
          {"supply", "mine", "mining", "smelter", "smelters", "output", "production", "deficit", "shortage", "disruption"},
          "• **Mines and processing plants:** Disruptions, energy costs, or output shifts change physical supply.",
      ),
      (
          {"demand", "china", "industrial", "manufacturing", "economy", "economic", "growth", "fed", "rate", "rates", "dollar"},
          "• **Factory activity and economy:** Industrial demand, macro data, and rates shape buyer momentum.",
      ),
  ]

  if not items:
    return (
        "Mixed",
        0,
        f"No recent news headlines are available for **{commodity}** right now.",
    )

  score = 0
  matched = []
  for art in items:
    tokens = {
        w.strip(".,:;!?()\"'“”‘’[]").lower() for w in art["title"].split()
    }
    score += len(tokens & bullish_words) - len(tokens & bearish_words)
    for kw_set, desc in plain_causes:
      if (tokens & kw_set) and desc not in matched:
        matched.append(desc)

  if score > 1:
    label = "Bullish"
    meaning = f"Recent headlines for **{commodity}** lean **Bullish** (more signals pointing toward firmer demand, tighter supply, or higher prices)."
  elif score < -1:
    label = "Bearish"
    meaning = f"Recent headlines for **{commodity}** lean **Bearish** (more signals pointing toward softer demand, higher supply/stocks, or lower prices)."
  else:
    label = "Mixed"
    meaning = f"Recent headlines for **{commodity}** are **Mixed** (supportive and cautious headlines are balanced)."

  if not matched:
    matched = [
        "• **Daily price action:** Recent headlines focus mostly on routine price moves and market commentary."
    ]

  full_text = (
      f"{meaning}\n\n"
      "**Key drivers in recent headlines:**\n"
      + "\n".join(matched)
      + f'\n\n**Key headline:** "{items[0]["title"]}" ({items[0]["source"]}).'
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
    fig.update_layout(
        margin=dict(l=10, r=10, t=45, b=10),
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True)
  else:
    st.warning(
        f"No price series returned for {commodity_name} ({ticker}) in {range_label} with interval '{interval}'."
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
      f"Product: **{product_label}** | Fixed reference Conversion Premium added: **+${premium_val:,.0f} / MT**"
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
    fig.update_layout(
        margin=dict(l=10, r=10, t=45, b=10),
        hovermode="x unified",
        legend=dict(
            orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0
        ),
    )
    st.plotly_chart(fig, use_container_width=True)
  else:
    st.warning(
        f"No price series returned for {commodity_name} ({ticker}) from {start_d.isoformat()} to {end_d.isoformat()}."
    )


today = datetime.date.today()
if "start_date_val" not in st.session_state:
  st.session_state.start_date_val = today - datetime.timedelta(days=365)
if "end_date_val" not in st.session_state:
  st.session_state.end_date_val = today
if "freq_val" not in st.session_state:
  st.session_state.freq_val = "1d"


def set_preset(days_back: int):
  end_d = datetime.date.today()
  start_d = end_d - datetime.timedelta(days=days_back)
  st.session_state.start_date_val = start_d
  st.session_state.end_date_val = end_d
  st.session_state.freq_val = auto_sampling_interval(days_back)


tab_market, tab_combined, tab_premiums, tab_sentiment = st.tabs(
    [
        "📊 Market & Real Trend",
        "➕ Price + Conversion Premium",
        "🏭 Conversion Premiums",
        "📰 Sentiment & Market News",
    ]
)

with tab_market:
  st.markdown("**Quick Presets:**")
  p1, p2, p3, p4 = st.columns(4)
  p1.button("1M", on_click=set_preset, args=(30,), use_container_width=True)
  p2.button("3M", on_click=set_preset, args=(90,), use_container_width=True)
  p3.button("6M", on_click=set_preset, args=(180,), use_container_width=True)
  p4.button("1Y", on_click=set_preset, args=(365,), use_container_width=True)

  d_col1, d_col2 = st.columns(2)
  with d_col1:
    start_date = st.date_input(
        "Start Date",
        value=st.session_state.start_date_val,
        max_value=today,
    )
  with d_col2:
    end_date = st.date_input(
        "End Date",
        value=max(st.session_state.end_date_val, start_date),
        min_value=start_date,
        max_value=today,
    )

  st.session_state.start_date_val = start_date
  st.session_state.end_date_val = end_date

  freq_options = ["1d", "1wk", "1mo"]
  current_freq_idx = (
      freq_options.index(st.session_state.freq_val)
      if st.session_state.freq_val in freq_options
      else 0
  )
  sampling_interval = st.selectbox(
      "Sampling Frequency",
      freq_options,
      index=current_freq_idx,
  )
  st.session_state.freq_val = sampling_interval

  range_label = f"{start_date.isoformat()} → {end_date.isoformat()}"

  render_commodity_block(
      "Copper", "HG=F", start_date, end_date, sampling_interval, range_label
  )
  st.divider()
  render_commodity_block(
      "Aluminum", "ALI=F", start_date, end_date, sampling_interval, range_label
  )

with tab_combined:
  st.subheader("Commodity Price + Conversion Premium ($/MT)")
  comb_c1, comb_c2, comb_c3, comb_c4 = st.columns(4)
  with comb_c1:
    comb_region = st.selectbox("Region", ["EU", "America"])
  with comb_c2:
    comb_start = st.date_input(
        "Start Date",
        value=st.session_state.start_date_val,
        max_value=today,
        key="c_start",
    )
  with comb_c3:
    comb_end = st.date_input(
        "End Date",
        value=max(st.session_state.end_date_val, comb_start),
        min_value=comb_start,
        max_value=today,
        key="c_end",
    )
  with comb_c4:
    comb_interval = st.selectbox(
        "Sampling Frequency",
        ["1d", "1wk", "1mo"],
        index=["1d", "1wk", "1mo"].index(sampling_interval),
        key="c_freq",
    )

  p_sel1, p_sel2 = st.columns(2)
  with p_sel1:
    cu_product = st.selectbox(
        "Copper Product Form",
        list(CONVERSION_PREMIUM_CONFIG["Copper"].keys()),
    )
  with p_sel2:
    al_product = st.selectbox(
        "Aluminum Product Form",
        list(CONVERSION_PREMIUM_CONFIG["Aluminum"].keys()),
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

with tab_premiums:
  st.subheader("Regional Conversion Premiums & Volume-Ranked Suppliers")
  cu_m_news = fetch_monthly_premium_news(
      "copper premium LME tariff energy Europe US", max_items=4
  )
  al_m_news = fetch_monthly_premium_news(
      "aluminum premium LME Midwest tariff energy", max_items=4
  )
  cu_shift, cu_shift_desc = compute_monthly_news_delta(cu_m_news)
  al_shift, al_shift_desc = compute_monthly_news_delta(al_m_news)

  st.info(
      f"**Monthly News-Based Estimate (~30-day cache):** "
      f"Copper: **{cu_shift_desc}** | Aluminum: **{al_shift_desc}**."
  )

  def adjust_range(low_base: int, high_base: int, shift: int) -> str:
    low_v = max(0, low_base + shift)
    high_v = max(low_v + 50, high_base + shift)
    return f"${low_v:,} – ${high_v:,} (base ${low_base:,} – ${high_base:,})"

  st.markdown("### 1. Conversion Premium Benchmarks: EU vs. America (USD / MT)")
  premium_comparison = pd.DataFrame(
      [
          {
              "Commodity": "Copper",
              "Product Form": "Smooth / Plain Copper Tubes",
              "EU Monthly News-Adjusted ($/MT)": adjust_range(950, 1350, cu_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range(750, 1150, cu_shift),
          },
          {
              "Commodity": "Copper",
              "Product Form": "Inner-Grooved / Precision Tubes",
              "EU Monthly News-Adjusted ($/MT)": adjust_range(1250, 1700, cu_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range(1000, 1450, cu_shift),
          },
          {
              "Commodity": "Aluminum",
              "Product Form": "Heat Exchanger Fin Stock / Strip",
              "EU Monthly News-Adjusted ($/MT)": adjust_range(700, 1050, al_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range(650, 950, al_shift),
          },
          {
              "Commodity": "Aluminum",
              "Product Form": "Microchannel / Extruded Profiles",
              "EU Monthly News-Adjusted ($/MT)": adjust_range(1450, 2100, al_shift),
              "America Monthly News-Adjusted ($/MT)": adjust_range(1300, 1900, al_shift),
          },
      ]
  )
  st.dataframe(premium_comparison, use_container_width=True, hide_index=True)

  st.markdown("### 2. Major Copper Tube & Fabrication Suppliers (By Volume / Relevance)")
  copper_suppliers = pd.DataFrame(
      [
          {"Rank": 1, "Supplier": "Golden Dragon / Hailiang Group", "Primary Hubs": "China, Mexico, Global"},
          {"Rank": 2, "Supplier": "Wieland Group", "Primary Hubs": "Germany, Europe, USA"},
          {"Rank": 3, "Supplier": "Mueller Industries", "Primary Hubs": "USA, Mexico, UK"},
          {"Rank": 4, "Supplier": "KME Group", "Primary Hubs": "Germany, Italy, Europe"},
          {"Rank": 5, "Supplier": "Luvata", "Primary Hubs": "Europe, Asia, Americas"},
      ]
  )
  st.dataframe(copper_suppliers, use_container_width=True, hide_index=True)

  st.markdown("### 3. Major Aluminum Coil, Fin Stock & Rolled Suppliers (By Volume / Relevance)")
  aluminum_suppliers = pd.DataFrame(
      [
          {"Rank": 1, "Supplier": "Novelis", "Primary Hubs": "North America, Europe, Asia, South America"},
          {"Rank": 2, "Supplier": "China Hongqiao / China Aluminum (Chalco)", "Primary Hubs": "China, Global"},
          {"Rank": 3, "Supplier": "Gränges", "Primary Hubs": "Europe, Americas, Asia"},
          {"Rank": 4, "Supplier": "Constellium", "Primary Hubs": "Europe, North America"},
          {"Rank": 5, "Supplier": "Norsk Hydro", "Primary Hubs": "Europe, Americas"},
      ]
  )
  st.dataframe(aluminum_suppliers, use_container_width=True, hide_index=True)

with tab_sentiment:
  st.subheader("Commodity Sentiment & Live Market News")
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
      for art in copper_news:
        pub_str = f" — *{art['published']}*" if art["published"] else ""
        if art["link"]:
          st.markdown(
              f"- [{art['title']}]({art['link']}) ({art['source']}){pub_str}"
          )
        else:
          st.markdown(f"- {art['title']} ({art['source']}){pub_str}")

    with col_al:
      st.markdown("### Aluminum")
      al_sentiment, al_score, al_brief = analyze_sentiment_and_brief(
          "Aluminum", aluminum_news
      )
      st.metric("Headline Sentiment", al_sentiment, f"Score: {al_score:+d}")
      st.info(al_brief)
      for art in aluminum_news:
        pub_str = f" — *{art['published']}*" if art["published"] else ""
        if art["link"]:
          st.markdown(
              f"- [{art['title']}]({art['link']}) ({art['source']}){pub_str}"
          )
        else:
          st.markdown(f"- {art['title']} ({art['source']}){pub_str}")
