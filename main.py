import os
import sys

import uvicorn
from loguru import logger

from app.config import config
from app.security.network import UnsafeBindError, check_bind_safety

if __name__ == "__main__":
    try:
        check_bind_safety(config.listen_host, config.app.get("api_key", ""), os.environ)
    except UnsafeBindError as exc:
        logger.error(str(exc))
        sys.exit(2)
    logger.info(f"start server on {config.listen_host}:{config.listen_port}")
    # FFmpeg 探测已经移到 app/services/task.py 的共享任务流水线里，这样
    # API、CLI 和 WebUI 三条路径都能统一覆盖，这里不再单独检查。
    uvicorn.run(
        app="app.asgi:app",
        host=config.listen_host,
        port=config.listen_port,
        reload=config.reload_debug,
        log_level="warning",
    )
