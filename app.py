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
  """Bullish / Bearish / Mixed sentiment with clear plain-language causes."""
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
          "• **Available metal in warehouses:** When metal stored in exchange warehouses drops or moves unevenly between regions, buyers can face tighter immediate availability.",
      ),
      (
          {"tariff", "tariffs", "duty", "duties", "trade", "import", "imports", "export", "exports"},
          "• **Import taxes and trade rules:** Tariffs and shipping/trade rules can raise landed costs and shift flows between regions.",
      ),
      (
          {"supply", "mine", "mining", "smelter", "smelters", "output", "production", "deficit", "shortage", "disruption"},
          "• **Mines and processing plants:** Disruptions, power limits, or lower factory output affect how much metal reaches the market.",
      ),
      (
          {"demand", "china", "industrial", "manufacturing", "economy", "economic", "growth", "fed", "rate", "rates", "dollar"},
          "• **Factory activity and economy:** Industrial demand, manufacturing orders, currency shifts, and interest rate expectations shape buying momentum.",
      ),
  ]

  if not items:
    return (
        "Mixed",
        0,
        f"No recent news headlines are available for **{commodity}** right now. Try clicking the button again later.",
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
    meaning = (
        f"Recent headlines for **{commodity}** are **Bullish**: news flow points more toward "
        "stronger demand, tighter supply, or upward price pressure."
    )
  elif score < -1:
    label = "Bearish"
    meaning = (
        f"Recent headlines for **{commodity}** are **Bearish**: news flow points more toward "
        "softer demand, higher supply/stocks, or downward price pressure."
    )
  else:
    label = "Mixed"
    meaning = (
        f"Recent headlines for **{commodity}** are **Mixed**: some stories point to higher prices or strong demand, "
        "while others point to caution, tariffs, or slower activity."
    )

  if not matched:
    matched = [
        "• **Daily price action:** Recent headlines focus mostly on routine price moves and trading commentary."
    ]

  causes_text = "\n".join(matched)
  example_line = f'**Key headline:** "{items[0]["title"]}" ({items[0]["source"]}).'
  full_text = (
      f"{meaning}\n\n"
      f"**Why this is happening (based on the headlines):**\n{causes_text}\n\n"
      f"**Practical takeaway:** Use the sentiment tag together with the articles below to see whether the main news drivers support higher or lower prices.\n\n"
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
      f"Product: **{product_label}** | Conversion Premium added to each point: **+${premium_val:,.0f} / MT**"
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
default_start = today - datetime.timedelta(days=365)
if "mkt_start_input" not in st.session_state:
  st.session_state["mkt_start_input"] = default_start
if "mkt_end_input" not in st.session_state:
  st.session_state["mkt_end_input"] = today
if "mkt_sampling_freq" not in st.session_state:
  st.session_state["mkt_sampling_freq"] = auto_sampling_interval(365)


def _apply_preset_range(days_back: int):
  end_d = datetime.date.today()
  start_d = end_d - datetime.timedelta(days=days_back)
  st.session_state["mkt_start_input"] = start_d
  st.session_state["mkt_end_input"] = end_d
  st.session_state["mkt_sampling_freq"] = auto_sampling_interval(days_back)


# -------------------------------------------------------------------------
# TAB 1: MARKET & REAL TREND (Presets + Start/End dates + Sampling Frequency)
# -------------------------------------------------------------------------
with tab_market:
  st.markdown("**Quick Presets:**")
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
        max_value=today,
        key="mkt_start_input",
    )
  with d_col2:
    end_date = st.date_input(
        "End Date",
        min_value=start_date,
        max_value=today,
        key="mkt_end_input",
    )
