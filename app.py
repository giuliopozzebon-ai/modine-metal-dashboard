import datetime
import html
import re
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
    "Market trends, regional conversion premiums, and plain-language market news"
)

LBS_PER_METRIC_TON = 2204.62262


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
        s = (
            close_col.iloc[:, 0]
            if isinstance(close_col, pd.DataFrame)
            else close_col
        )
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


def _strip_html(raw_html: str) -> str:
  no_tags = re.sub(r"<[^>]+>", " ", raw_html or "")
  unescaped = html.unescape(no_tags)
  return re.sub(r"\s+", " ", unescaped).strip()


@st.cache_data(ttl=1800)
def fetch_commodity_news(query: str, max_items: int = 5):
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
    desc_el = item.find("description")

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
    raw_desc = desc_el.text if desc_el is not None and desc_el.text else ""
    clean_desc = _strip_html(raw_desc)

    if clean_title:
      items.append(
          {
              "title": clean_title,
              "source": source,
              "published": pub_date,
              "link": link,
              "snippet": clean_desc,
          }
      )
  return items


def explain_article_simply(metal_name: str, article: dict) -> str:
  """Translate a news headline + snippet into everyday, zero-jargon language."""
  combined_text = f"{article.get('title', '')} {article.get('snippet', '')}"
  tokens = {
      w.strip(".,:;!?()\"'“”‘’[]").lower() for w in combined_text.split()
  }

  up_words = {
      "surge", "surges", "rally", "rallies", "gain", "gains", "rise", "rises",
      "high", "record", "shortage", "deficit", "tight", "squeeze", "demand",
      "rebound", "bullish", "strong", "boost", "climbs", "jumps",
  }
  down_words = {
      "fall", "falls", "drop", "drops", "slump", "plunge", "sink", "sinks",
      "low", "weak", "slowdown", "surplus", "glut", "bearish", "loss", "losses",
      "concerns", "fears", "drag", "slides", "weighs",
  }

  has_up = bool(tokens & up_words)
  has_down = bool(tokens & down_words)

  if has_up and not has_down:
    price_part = f"The price of {metal_name.lower()} is going up (or facing pressure to become more expensive)"
  elif has_down and not has_up:
    price_part = f"The price of {metal_name.lower()} is going down (or facing pressure to become cheaper)"
  else:
    price_part = f"The price of {metal_name.lower()} is moving around as buyers and sellers react to new events"

  reasons = []
  if tokens & {"tariff", "tariffs", "duty", "duties", "import", "imports", "export", "exports", "trade"}:
    reasons.append("governments are changing taxes or rules on bringing metal from one country to another")
  if tokens & {"inventory", "inventories", "stock", "stocks", "warehouse", "warehouses", "lme", "comex", "shfe"}:
    reasons.append("the amount of metal sitting in storage warehouses is changing")
  if tokens & {"supply", "mine", "mining", "smelter", "smelters", "output", "production", "shortage", "deficit", "disruption"}:
    reasons.append("mines and factories that produce the metal are making more or less of it than expected")
  if tokens & {"demand", "china", "industrial", "manufacturing", "economy", "economic", "growth", "construction"}:
    reasons.append("factories and builders around the world are ordering more or fewer metal parts")
  if tokens & {"dollar", "fed", "rate", "rates", "inflation"}:
    reasons.append("changes in the value of the US dollar and borrowing costs make buying metal easier or harder")

  if reasons:
    why_part = "because " + " and ".join(reasons[:2]) + "."
  else:
    why_part = "based on everyday buying and selling between companies that produce and use the metal."

  return f"**In simple words:** {price_part} {why_part}"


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
          "• **Metal stored in warehouses:** The amount of metal sitting in major storage hubs is rising or falling.",
      ),
      (
          {"tariff", "tariffs", "duty", "duties", "trade", "import", "imports", "export", "exports"},
          "• **Border taxes and trade rules:** New import taxes or shipping rules are changing how much it costs to move metal between countries.",
      ),
      (
          {"supply", "mine", "mining", "smelter", "smelters", "output", "production", "deficit", "shortage", "disruption"},
          "• **Mines and processing plants:** Slowdowns, power limits, or production changes are affecting how much metal is available.",
      ),
      (
          {"demand", "china", "industrial", "manufacturing", "economy", "economic", "growth", "fed", "rate", "rates", "dollar"},
          "• **Factory orders and economy:** Changes in construction, manufacturing, and currency values are shifting how much metal companies want to buy.",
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
    meaning = (
        f"Overall mood for **{commodity}** is **Bullish** — meaning most news points to "
        "stronger buying or tighter supply, which tends to push prices up."
    )
  elif score < -1:
    label = "Bearish"
    meaning = (
        f"Overall mood for **{commodity}** is **Bearish** — meaning most news points to "
        "slower buying or plenty of available metal, which tends to push prices down."
    )
  else:
    label = "Mixed"
    meaning = (
        f"Overall mood for **{commodity}** is **Mixed** — some news points to prices rising "
        "while other news points to caution or slower demand."
    )

  if not matched:
    matched = [
        "• **Everyday buying and selling:** Recent stories mostly report routine price ups and downs rather than one big event."
    ]

  full_text = (
      f"{meaning}\n\n"
      "**Main reasons behind the news:**\n" + "\n".join(matched)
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


tab_market, tab_premiums, tab_sentiment = st.tabs(
    [
        "📊 Market & Real Trend",
