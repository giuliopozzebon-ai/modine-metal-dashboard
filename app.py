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
    price_part = f"The price of {metal_name.lower()} is going down (or facing pressure to become cheaper
