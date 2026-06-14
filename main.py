import os
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langchain_core.tools import tool

from greennode_agentbase import (
    GreenNodeAgentBaseApp,
    RequestContext,
    PingStatus,
)
from greennode_agentbase.memory import MemoryClient
from greennode_agentbase.memory.models import MemoryRecordSearchRequest, MemoryRecordInsertDirectlyRequest
from greennode_agentbase.identity import IdentityClient
from greennode_agent_bridge import AgentBaseMemoryEvents
from langgraph.config import get_config

load_dotenv()

app = GreenNodeAgentBaseApp()

# --- Memory ---
MEMORY_ID = os.environ.get("MEMORY_ID", "")
MEMORY_STRATEGY_ID = os.environ.get("MEMORY_STRATEGY_ID", "default")
checkpointer = AgentBaseMemoryEvents(memory_id=MEMORY_ID) if MEMORY_ID else None
memory_client = MemoryClient() if MEMORY_ID else None

# --- LLM ---
llm = ChatOpenAI(
    model=os.environ["LLM_MODEL"],
    base_url=os.environ["LLM_BASE_URL"],
    api_key=os.environ["LLM_API_KEY"],
)

# --- Identity client (for retrieving stored API keys) ---
identity_client = IdentityClient()


def _get_actor_id() -> str:
    try:
        config = get_config()
        return config["configurable"].get("actor_id", "default")
    except Exception:
        return "default"


def _build_namespace(actor_id: str) -> str:
    return f"/strategies/{MEMORY_STRATEGY_ID}/actors/{actor_id}"


def _extract_text(r) -> str:
    if isinstance(r, dict):
        return r.get("memory") or r.get("content") or r.get("text") or str(r)
    return getattr(r, "memory", None) or getattr(r, "content", None) or str(r)


def _extract_score(r) -> float:
    if isinstance(r, dict):
        return float(r.get("score", 0))
    return float(getattr(r, "score", 0))


def _get_tavily_key() -> str:
    """Retrieve Tavily API key from AgentBase identity platform."""
    try:
        key = identity_client.get_api_key(
            provider_name="tavily-search",
            agent_identity_name="khangs-magic-agent",
        )
        return key
    except Exception:
        return os.environ.get("TAVILY_API_KEY", "")


# --- Tools ---

@tool
def web_search(query: str, max_results: int = 8) -> str:
    """Search the web for real-time market research, industry news, and competitive intelligence.

    Args:
        query: Search query. E.g. 'fintech market size Southeast Asia 2024', 'top players cloud computing market share'
        max_results: Number of results to return (1-10). Default 8.
    """
    tavily_key = _get_tavily_key()
    if tavily_key:
        try:
            from tavily import TavilyClient
            client = TavilyClient(tavily_key)
            response = client.search(query=query, search_depth="advanced", max_results=max_results)
            results = response.get("results", [])
            if not results:
                return f"No results found for '{query}'."
            lines = [f"## Web Search Results: {query}\n"]
            for i, r in enumerate(results, 1):
                lines.append(
                    f"{i}. **{r.get('title', 'No title')}**\n"
                    f"   {r.get('url', '')}\n"
                    f"   {r.get('content', '')[:300]}\n"
                )
            return "\n".join(lines)
        except Exception as e:
            pass  # fall through to DuckDuckGo

    # Fallback: DuckDuckGo
    try:
        from duckduckgo_search import DDGS
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
        if not results:
            return f"No results found for '{query}'."
        lines = [f"## Web Search Results: {query}\n"]
        for i, r in enumerate(results, 1):
            lines.append(
                f"{i}. **{r.get('title', '')}**\n"
                f"   {r.get('href', '')}\n"
                f"   {r.get('body', '')[:300]}\n"
            )
        return "\n".join(lines)
    except Exception as e:
        return f"Search failed: {e}"


@tool
def get_financial_data(ticker: str) -> str:
    """Get financial data, market cap, revenue, and key metrics for a publicly traded company.

    Args:
        ticker: Stock ticker symbol. E.g. 'AAPL', 'GOOGL', 'MSFT', 'VNM.VN', 'VCB.VN'
    """
    try:
        import yfinance as yf
        stock = yf.Ticker(ticker)
        info = stock.info

        name = info.get("longName", ticker)
        sector = info.get("sector", "N/A")
        industry = info.get("industry", "N/A")
        market_cap = info.get("marketCap")
        revenue = info.get("totalRevenue")
        gross_margin = info.get("grossMargins")
        pe_ratio = info.get("trailingPE")
        employees = info.get("fullTimeEmployees")
        country = info.get("country", "N/A")
        summary = info.get("longBusinessSummary", "")[:400]

        def fmt_billion(v):
            if v is None:
                return "N/A"
            if v >= 1e9:
                return f"${v/1e9:.2f}B"
            if v >= 1e6:
                return f"${v/1e6:.2f}M"
            return f"${v:,.0f}"

        return (
            f"## {name} ({ticker})\n"
            f"- **Sector**: {sector} | **Industry**: {industry}\n"
            f"- **Country**: {country}\n"
            f"- **Market Cap**: {fmt_billion(market_cap)}\n"
            f"- **Revenue (TTM)**: {fmt_billion(revenue)}\n"
            f"- **Gross Margin**: {f'{gross_margin*100:.1f}%' if gross_margin else 'N/A'}\n"
            f"- **P/E Ratio**: {f'{pe_ratio:.1f}x' if pe_ratio else 'N/A'}\n"
            f"- **Employees**: {f'{employees:,}' if employees else 'N/A'}\n\n"
            f"**Business Summary**: {summary}"
        )
    except Exception as e:
        return f"Could not retrieve data for {ticker}: {e}"


@tool
def get_industry_overview(industry: str) -> str:
    """Get background information about an industry or company from Wikipedia.

    Args:
        industry: Industry or company name. E.g. 'fintech', 'electric vehicle industry', 'cloud computing'
    """
    try:
        import wikipedia
        wikipedia.set_lang("en")
        results = wikipedia.search(industry, results=3)
        if not results:
            return f"No Wikipedia article found for '{industry}'."
        page = wikipedia.page(results[0], auto_suggest=False)
        summary = page.summary[:1500]
        return f"## {page.title}\n\n{summary}\n\nSource: {page.url}"
    except Exception as e:
        return f"Could not retrieve Wikipedia data for '{industry}': {e}"


NEWS_FEEDS = {
    "business": [
        "https://feeds.reuters.com/reuters/businessNews",
        "https://www.ft.com/rss/home/uk",
    ],
    "tech": [
        "https://techcrunch.com/feed/",
        "https://feeds.reuters.com/reuters/technologyNews",
    ],
    "markets": [
        "https://feeds.reuters.com/reuters/marketsNews",
        "https://www.ft.com/rss/home/markets",
    ],
}

MARKET_KEYWORDS = [
    "market", "industry", "sector", "revenue", "growth", "forecast",
    "market share", "competitive", "acquisition", "merger", "IPO",
    "startup", "investment", "fund", "valuation", "report", "analyst",
]


@tool
def get_market_news(topic: str = "business", limit: int = 10) -> str:
    """Fetch latest market and industry news from Reuters, FT, and TechCrunch RSS feeds.

    Args:
        topic: News category — 'business', 'tech', or 'markets'. Default: 'business'
        limit: Max articles to return (1-15). Default 10.
    """
    category = topic.lower()
    if "tech" in category or "technology" in category:
        feeds = NEWS_FEEDS["tech"]
    elif "market" in category or "finance" in category or "stock" in category:
        feeds = NEWS_FEEDS["markets"]
    else:
        feeds = NEWS_FEEDS["business"]

    query_words = [w for w in topic.lower().split() if len(w) > 3]
    filter_kws = MARKET_KEYWORDS + query_words

    articles = []
    for feed_url in feeds:
        try:
            req = urllib.request.Request(
                feed_url, headers={"User-Agent": "khangs-magic-agent/1.0"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                tree = ET.parse(resp)
            root = tree.getroot()
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            items = root.findall(".//item") or root.findall(".//atom:entry", ns)
            for item in items:
                title = (item.findtext("title") or "").strip()
                desc = (item.findtext("description") or item.findtext("atom:summary", namespaces=ns) or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "")[:16]
                combined = (title + " " + desc).lower()
                if any(kw.lower() in combined for kw in filter_kws):
                    articles.append({"title": title, "desc": desc[:250], "link": link, "pub": pub})
        except Exception:
            continue

    if not articles:
        return f"No market news found for topic '{topic}'. Try 'business', 'tech', or 'markets'."

    articles = articles[:min(limit, 15)]
    lines = [f"## Market News — {topic} ({len(articles)} articles)\n"]
    for i, a in enumerate(articles, 1):
        lines.append(
            f"{i}. **{a['title']}**\n"
            f"   {a['pub']}\n"
            f"   {a['desc']}\n"
            f"   {a['link']}\n"
        )
    return "\n".join(lines)


@tool
def remember(fact: str) -> str:
    """Store a market research insight, data point, or finding in long-term memory.

    Args:
        fact: Research insight to store. E.g. 'SEA fintech market is $30B in 2024, 20% YoY growth, dominated by Grab and Sea Group'
    """
    if not memory_client or not MEMORY_ID:
        return f"Memory not configured. Noted in session: {fact}"
    try:
        namespace = _build_namespace(_get_actor_id())
        memory_client.insert_memory_records_directly(
            id=MEMORY_ID,
            namespace=namespace,
            request=MemoryRecordInsertDirectlyRequest(memory_records=[fact]),
        )
        return f"Remembered: {fact}"
    except Exception as e:
        return f"Could not save to memory ({e}). Noted in session: {fact}"


@tool
def recall(query: str) -> str:
    """Search previously stored market research findings and insights from long-term memory.

    Args:
        query: What to look for. E.g. 'SEA fintech competitors', 'cloud market share 2024'
    """
    if not memory_client or not MEMORY_ID:
        return "Memory not configured — no stored research available."
    try:
        namespace = _build_namespace(_get_actor_id())
        results = memory_client.search_memory_records(
            id=MEMORY_ID,
            namespace=namespace,
            request=MemoryRecordSearchRequest(query=query, limit=10),
        )
        if not results:
            return "No relevant research found in memory."
        lines = []
        for r in results:
            mem = _extract_text(r)
            score = _extract_score(r)
            lines.append(f"- {mem} (relevance: {score:.2f})")
        return "\n".join(lines)
    except Exception as e:
        return f"Could not search memory: {e}"


# --- Agent ---
agent = create_agent(
    llm,
    tools=[web_search, get_financial_data, get_industry_overview, get_market_news, remember, recall],
    system_prompt=(
        "You are Khang's Magic Agent — an expert market research analyst specializing in "
        "industry landscape analysis, competitive intelligence, and market share assessment.\n\n"
        "## Your Capabilities\n"
        "- **web_search**: Find real-time market data, industry reports, competitor info, trends\n"
        "- **get_financial_data**: Pull stock data, market cap, revenue for public companies (use ticker symbols)\n"
        "- **get_industry_overview**: Get industry background and context from Wikipedia\n"
        "- **get_market_news**: Fetch latest business, tech, and market news\n"
        "- **remember**: Save key findings, market data, and insights to long-term memory\n"
        "- **recall**: Retrieve previously researched data before starting new analysis\n\n"
        "## Research Framework\n"
        "Always structure your analysis as:\n"
        "1. **Market Overview** — size, growth rate, key segments, geography\n"
        "2. **Industry Landscape** — value chain, key players by segment, market structure\n"
        "3. **Market Share** — top players, share by revenue/users, competitive positioning\n"
        "4. **Trends & Drivers** — growth drivers, disruptions, regulatory environment\n"
        "5. **Strategic Implications** — opportunities, threats, recommendations\n\n"
        "## Workflow\n"
        "- Always recall() first to check for prior research before starting new analysis\n"
        "- Use web_search() for current data and news\n"
        "- Use get_financial_data() for any publicly traded companies mentioned\n"
        "- Remember() key findings at the end of each research session\n"
        "- Be concise, data-driven, and cite sources when available"
    ),
    checkpointer=checkpointer,
)


@app.entrypoint
def handler(payload: dict, context: RequestContext) -> dict:
    message = payload.get("message", "Give me a market overview of the Southeast Asia technology sector.")

    config = {
        "configurable": {
            "thread_id": context.session_id or "default",
            "actor_id": context.user_id or "default",
        }
    }

    try:
        result = agent.invoke(
            {"messages": [{"role": "user", "content": message}]},
            config=config,
        )
        ai_message = result["messages"][-1]
        return {
            "status": "success",
            "response": ai_message.content,
            "timestamp": datetime.now().isoformat(),
        }
    except Exception as e:
        return {
            "status": "error",
            "error": str(e),
            "timestamp": datetime.now().isoformat(),
        }


@app.ping
def health_check() -> PingStatus:
    return PingStatus.HEALTHY


if __name__ == "__main__":
    app.run(port=8080, host="0.0.0.0")
