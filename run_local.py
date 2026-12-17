"""Windows 本地入口。网页和三个专家共享短时缓存。"""
import os
import threading

from app import app
from feed_agents import SERVICES, serve


if __name__ == "__main__":
    if not os.getenv("MYSQL_PASSWORD"):
        os.environ.setdefault("SMARTVOYAGE_FEED", "live")
    for service in SERVICES:
        threading.Thread(target=serve, args=service, daemon=True).start()
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("SMARTVOYAGE_PORT", "8517")))

