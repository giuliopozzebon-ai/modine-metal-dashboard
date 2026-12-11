import datetime
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import pandas as pd
import plotly.express as px
import streamlit as st
import yfinance as yf

# Page configuration (mobile-friendly wide layout)
st.set_page_config(
    page_title="Metal Market & Conversion Intelligence",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Mobile-responsive CSS adjustments
st.markdown(
    """
    <style>
        .block-container {
            padding-top: 1.25rem;
            padding-bottom: 2rem;
            padding-left: 1rem;
            padding-right: 1rem;
        }
        [data-testid="stMetricValue"] {
            font-size: clamp(1.25rem, 4vw, 2rem);
        }
        .stTabs [data-baseweb="tab-list"] {
            gap: 0.5rem;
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
    "Market trends, regional conversion premiums, and live commodity news sentiment"
)

# Sidebar controls (used for Market & Real Trend)
st.sidebar.header("Market Controls")
commodity_choice = st.sidebar.selectbox(
    "Select Commodity",
    ["Copper", "Aluminum"],
)

timeframe_options = ["1M", "3M", "6M", "1Y", "2Y", "5Y", "Custom"]
timeframe_choice = st.sidebar.selectbox(
    "Time Range",
    timeframe_options,
    index=3,  # Default: 1Y
)

today = datetime.date.today()
custom_start = today - datetime.timedelta(days=365)
custom_end = today

if timeframe_choice == "Custom":
  st.sidebar.markdown("**Custom Date Range**")
  custom_start = st.sidebar.date_input(
      "Start Date",
      value=today - datetime.timedelta(days=180),
      max_value=today,
  )
  custom_end = st.sidebar.date_input(
      "End Date",
      value=today,
      min_value=custom_start,
      max_value=today,
  )


def get_sampling_interval(days_span: int) -> str:
  """Automatically adjust sampling frequency based on time span."""
  if days_span <= 45:
    return "1d"
  elif days_span <= 400:
    return "1wk"
  else:
    return "1mo"


def resolve_range_and_interval(tf: str, start_dt: datetime.date, end_dt: datetime.date):
  preset_days = {
      "1M": 30,
      "3M": 90,
      "6M": 180,
      "1Y": 365,
      "2Y": 730,
      "5Y": 1825,
  }
  if tf == "Custom":
    span = max((end_dt - start_dt).days, 1)
    interval = get_sampling_interval(span)
    return start_dt, end_dt + datetime.timedelta(days=1), interval, span
  else:
    span = preset_days[tf]
    interval = get_sampling_interval(span)
    return today - datetime.timedelta(days=span), today + datetime.timedelta(days=1), interval, span


start_date, end_date, sampling_interval, total_days = resolve_range_and_interval(
    timeframe_choice, custom_start, custom_end
)

st.sidebar.info(
    f"Auto-adjusted sampling frequency: **{sampling_interval}** ({total_days} days)"
)


@st.cache_data(ttl=900)
def fetch_price_history(ticker: str, start_d: datetime.date, end_d: datetime.date, interval: str):
  try:
    df = yf.download(
        ticker,
        start=start_d.isoformat(),
        end=end_d.isoformat(),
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
    return df if not df.empty else None
  except Exception:
    return None


@st.cache_data(ttl=1800)
def fetch_commodity_news(query: str, max_items: int = 6):
  encoded_q = urllib.parse.quote(query)
  url = f"https://news.google.com/rss/search?q={encoded_q}&hl=en-US&gl=US&ceid=US:en"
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

    title = title_el.text.strip() if title_el is not None and title_el.text else ""
    link = link_el.text.strip() if link_el is not None and link_el.text else ""
    pub_date = pub_el.text.strip() if pub_el is not None and pub_el.text else ""
    source = source_el.text.strip() if source_el is not None and source_el.text else "News"
    if title:
      items.append(
          {
              "title": title,
              "source": source,
              "published": pub_date,
              "link": link,
          }
      )
  return items


def score_headlines_sentiment(headlines: list[str]):
  bullish_words = {
      "surge", "surges", "rally", "rallies", "gain", "gains", "rise", "rises",
      "high", "record", "shortage", "deficit", "tight", "squeeze", "demand",
      "rebound", "bullish", "strong", "boost",
  }
  bearish_words = {
      "fall", "falls", "drop", "drops", "slump", "plunge", "sink", "sinks",
      "low", "weak", "slowdown", "surplus", "glut", "bearish", "loss", "losses",
      "concerns", "fears", "tariff", "tariffs", "drag",
  }
  if not headlines:
    return "Neutral / No Live Feed", 0

  score = 0
  for h in headlines:
    tokens = {w.strip(".,:;!?()\"'").lower() for w in h.split()}
    score += len(tokens & bullish_words) - len(tokens & bearish_words)

  if score > 1:
    return "Bullish", score
  elif score < -1:
    return "Bearish", score
  return "Mixed / Neutral", score


# Main Tabs
tab_market, tab_premiums, tab_sentiment = st.tabs(
    [
        "📊 Market & Real Trend",
        "🏭 Conversion Premiums",
        "📰 Sentiment & Market News",
    ]
)

# -------------------------------------------------------------------------
# TAB 1: MARKET & REAL TREND
# -------------------------------------------------------------------------
with tab_market:
  ticker_map = {
      "Copper": "HG=F",
      "Aluminum": "ALI=F",
  }
  active_ticker = ticker_map[commodity_choice]

  st.subheader(f"{commodity_choice} Price Trend ({timeframe_choice})")
  df_hist = fetch_price_history(
      active_ticker, start_date, end_date, sampling_interval
  )

  if df_hist is not None and len(df_hist) >= 2:
    latest_val = float(df_hist["Close"].iloc[-1])
    prev_val = float(df_hist["Close"].iloc[-2])
    first_val = float(df_hist["Close"].iloc[0])
    step_delta = latest_val - prev_val
    period_pct = ((latest_val - first_val) / first_val) * 100 if first_val else 0.0

    c1, c2 = st.columns(2)
    c3, c4 = st.columns(2)
    c1.metric(
        label=f"Latest Quote ({active_ticker})",
        value=f"${latest_val:,.2f}",
        delta=f"{step_delta:+,.2f} vs prev bar",
    )
    c2.metric(
        label=f"Period Return ({timeframe_choice})",
        value=f"{period_pct:+.2f}%",
    )
    c3.metric(
        label="Sampling Frequency",
        value=sampling_interval,
    )
    c4.metric(
        label="Observations",
        value=str(len(df_hist)),
    )

    fig = px.line(
        df_hist,
        x=df_hist.index,
        y="Close",
        title=f"{commodity_choice} ({active_ticker}) — Interval: {sampling_interval}",
        labels={"index": "Date", "Close": "Price (USD)"},
    )
    fig.update_layout(
        margin=dict(l=10, r=10, t=45, b=10),
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True)
  else:
    st.error(
        f"Live market data for {commodity_choice} ({active_ticker}) could not be retrieved "
        f"for the selected range ({start_date} to {end_date}, interval {sampling_interval}). "
        "Try another timeframe or check back when the exchange feed responds."
    )

# -------------------------------------------------------------------------
# TAB 2: CONVERSION PREMIUMS (No commodity dropdown here; shows EU vs America)
# -------------------------------------------------------------------------
with tab_premiums:
  st.subheader("Regional Conversion Premiums & Volume-Ranked Suppliers")
  st.markdown(
      "Conversion premiums reflect fabrication, extrusion, rolling, energy, and compliance costs "
      "on top of base metal benchmarks. Values differ across **EU** and **America** due to energy "
      "costs, mill capacity, regional premiums, and trade rules."
  )

  st.markdown("### 1. Conversion Premium Benchmarks: EU vs. America (USD / MT)")
  premium_comparison = pd.DataFrame(
      [
          {
              "Commodity": "Copper",
              "Product Form": "Smooth / Plain Copper Tubes",
              "EU Conversion Premium ($/MT)": "$950 – $1,350",
              "America Conversion Premium ($/MT)": "$750 – $1,150",
              "Key Regional Drivers": "Higher EU power/labor & compliance vs. US/Mexico scale & USMCA logistics",
          },
          {
              "Commodity": "Copper",
              "Product Form": "Inner-Grooved / Precision Tubes",
              "EU Conversion Premium ($/MT)": "$1,250 – $1,700",
              "America Conversion Premium ($/MT)": "$1,000 – $1,450",
              "Key Regional Drivers": "Tighter tolerances & rifling throughput; Mexico/US scale vs. EU specialty mills",
          },
          {
              "Commodity": "Aluminum",
              "Product Form": "Heat Exchanger Fin Stock / Strip",
              "EU Conversion Premium ($/MT)": "$700 – $1,050",
              "America Conversion Premium ($/MT)": "$650 – $950",
              "Key Regional Drivers": "EU rolling/coating & energy costs vs. North American Midwest premium & mill supply",
          },
          {
              "Commodity": "Aluminum",
              "Product Form": "Microchannel / Extruded Profiles",
              "EU Conversion Premium ($/MT)": "$1,450 – $2,100",
              "America Conversion Premium ($/MT)": "$1,300 – $1,900",
              "Key Regional Drivers": "Die/extrusion complexity, alloy mix, and regional supply-demand balance",
          },
      ]
  )
  st.dataframe(premium_comparison, use_container_width=True, hide_index=True)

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
# TAB 3: SENTIMENT & MARKET NEWS
# -------------------------------------------------------------------------
with tab_sentiment:
  st.subheader("Commodity Sentiment & Live Market News")
  st.markdown(
      "Click the button below to fetch current market headlines for **Copper** and **Aluminum** "
      "and evaluate headline sentiment and key market drivers."
  )

  fetch_btn = st.button(
      "🔍 Fetch Copper & Aluminum Sentiment & News",
      type="primary",
      use_container_width=True,
  )

  if fetch_btn:
    with st.spinner("Fetching live market news for Copper and Aluminum..."):
      copper_news = fetch_commodity_news("copper market price LME COMEX", max_items=5)
      aluminum_news = fetch_commodity_news("aluminum market price LME premium", max_items=5)

    col_cu, col_al = st.columns(2)

    with col_cu:
      st.markdown("### Copper")
      cu_sentiment, cu_score = score_headlines_sentiment(
          [n["title"] for n in copper_news]
      )
      st.metric("Headline Sentiment", cu_sentiment, f"Score: {cu_score:+d}")
      if copper_news:
        for art in copper_news:
          pub_str = f" — *{art['published']}*" if art["published"] else ""
          if art["link"]:
            st.markdown(f"- [{art['title']}]({art['link']}) ({art['source']}){pub_str}")
          else:
            st.markdown(f"- {art['title']} ({art['source']}){pub_str}")
      else:
        st.info("No live copper headlines returned right now.")

    with col_al:
      st.markdown("### Aluminum")
      al_sentiment, al_score = score_headlines_sentiment(
          [n["title"] for n in aluminum_news]
      )
      st.metric("Headline Sentiment", al_sentiment, f"Score: {al_score:+d}")
      if aluminum_news:
        for art in aluminum_news:
          pub_str = f" — *{art['published']}*" if art["published"] else ""
          if art["link"]:
            st.markdown(f"- [{art['title']}]({art['link']}) ({art['source']}){pub_str}")
          else:
            st.markdown(f"- {art['title']} ({art['source']}){pub_str}")
      else:
        st.info("No live aluminum headlines returned right now.")
