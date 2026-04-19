from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pytrends.request import TrendReq
import httpx
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).parent / ".env")

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

NEWS_API_BASE = "https://newsapi.org/v2/everything"


@app.get("/")
async def root():
    return FileResponse("index.html")


@app.get("/api/trends")
async def get_trends(keyword: str, timeframe: str = "today 3-m"):
    valid_timeframes = ["now 7-d", "today 1-m", "today 3-m", "today 12-m"]
    if timeframe not in valid_timeframes:
        timeframe = "today 3-m"
    try:
        pytrends = TrendReq(hl="ja-JP", tz=540)
        pytrends.build_payload([keyword], timeframe=timeframe)
        df = pytrends.interest_over_time()

        if df.empty or keyword not in df.columns:
            return {"dates": [], "values": [], "keyword": keyword, "message": "データが見つかりませんでした"}

        df = df[df["isPartial"] == False]
        dates = df.index.strftime("%Y-%m-%d").tolist()
        values = df[keyword].tolist()

        return {"dates": dates, "values": values, "keyword": keyword}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Google Trends エラー: {str(e)}")


@app.get("/api/related")
async def get_related(keyword: str, timeframe: str = "today 3-m"):
    try:
        pytrends = TrendReq(hl="ja-JP", tz=540)
        pytrends.build_payload([keyword], timeframe=timeframe)
        related = pytrends.related_queries()

        top_queries = []
        rising_queries = []

        if keyword in related:
            top_df = related[keyword].get("top")
            rising_df = related[keyword].get("rising")

            if top_df is not None and not top_df.empty:
                top_queries = top_df.head(10).to_dict("records")
            if rising_df is not None and not rising_df.empty:
                rising_queries = rising_df.head(10).to_dict("records")

        return {"top": top_queries, "rising": rising_queries}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"関連クエリ取得エラー: {str(e)}")


@app.get("/api/news")
async def get_news(keyword: str, count: int = Query(default=10, le=20), lang: str = "jp"):
    api_key = os.getenv("NEWS_API_KEY")
    if not api_key or api_key == "your_news_api_key_here":
        return {"articles": [], "error": "NewsAPI キーが設定されていません。https://newsapi.org で無料取得できます。"}

    lang_map = {"ja": "jp", "en": "en", "jp": "jp"}
    api_lang = lang_map.get(lang, "jp")

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(NEWS_API_BASE, params={
                "q": keyword,
                "language": api_lang,
                "sortBy": "popularity",
                "pageSize": count,
                "apiKey": api_key,
            })

        if resp.status_code == 401:
            return {"articles": [], "error": "NewsAPI キーが無効です。"}
        if resp.status_code == 426:
            return {"articles": [], "error": "NewsAPI 無料プランの制限に達しました（100req/日）。"}
        if resp.status_code != 200:
            return {"articles": [], "error": f"NewsAPI エラー: {resp.status_code}"}

        data = resp.json()
        articles = []
        for a in data.get("articles", []):
            if a.get("title") == "[Removed]":
                continue
            articles.append({
                "title": a.get("title", ""),
                "description": a.get("description", ""),
                "url": a.get("url", ""),
                "source": a.get("source", {}).get("name", ""),
                "published_at": a.get("publishedAt", ""),
                "image": a.get("urlToImage", ""),
                "author": a.get("author", ""),
            })

        return {"articles": articles, "total": data.get("totalResults", 0)}
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="NewsAPI タイムアウト")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"ニュース取得エラー: {str(e)}")
