from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pytrends.request import TrendReq
import tweepy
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


@app.get("/api/tweets")
async def get_tweets(keyword: str, count: int = Query(default=10, le=10), lang: str = "ja"):
    bearer_token = os.getenv("X_BEARER_TOKEN")
    if not bearer_token or bearer_token == "your_bearer_token_here":
        return {"tweets": [], "error": "X API Bearer Token が設定されていません"}

    try:
        client = tweepy.Client(bearer_token=bearer_token, wait_on_rate_limit=False)

        lang_filter = f" lang:{lang}" if lang else ""
        query = f"{keyword} -is:retweet{lang_filter}"

        response = client.search_recent_tweets(
            query=query,
            max_results=max(10, count),
            tweet_fields=["created_at", "public_metrics", "text", "author_id"],
            expansions=["author_id"],
            user_fields=["name", "username", "profile_image_url"],
        )

        users = {}
        if response.includes and "users" in response.includes:
            for user in response.includes["users"]:
                users[user.id] = {
                    "name": user.name,
                    "username": user.username,
                    "avatar": getattr(user, "profile_image_url", None),
                }

        tweets = []
        if response.data:
            for tweet in response.data:
                metrics = tweet.public_metrics or {}
                tweets.append({
                    "id": str(tweet.id),
                    "text": tweet.text,
                    "created_at": tweet.created_at.isoformat() if tweet.created_at else None,
                    "url": f"https://x.com/i/web/status/{tweet.id}",
                    "metrics": {
                        "likes": metrics.get("like_count", 0),
                        "retweets": metrics.get("retweet_count", 0),
                        "replies": metrics.get("reply_count", 0),
                        "quotes": metrics.get("quote_count", 0),
                    },
                    "author": users.get(tweet.author_id, {"name": "Unknown", "username": "unknown"}),
                    "engagement": metrics.get("like_count", 0) + metrics.get("retweet_count", 0) * 2,
                })

            tweets.sort(key=lambda x: x["engagement"], reverse=True)

        return {"tweets": tweets[:count]}
    except tweepy.TooManyRequests:
        raise HTTPException(status_code=429, detail="X API レート制限に達しました。しばらく待ってから再試行してください。")
    except tweepy.Unauthorized:
        raise HTTPException(status_code=401, detail="X API 認証エラー。Bearer Token を確認してください。")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"X API エラー: {str(e)}")
