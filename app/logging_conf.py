"""统一日志配置：完整异常栈写 logs/agent.log，不进最终答案。

在 app 包导入时（__init__.py）调用一次 setup_logging()，幂等。
"""
import logging
from pathlib import Path

# 项目根目录下的 logs/
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
LOG_FILE = LOG_DIR / "agent.log"

LOGGER_NAME = "juxu"
_configured = False


def setup_logging() -> None:
    """配置 juxu logger：输出到 logs/agent.log，带时间戳/级别/logger 名。幂等。"""
    global _configured
    if _configured:
        return

    LOG_DIR.mkdir(parents=True, exist_ok=True)

    handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    # 避免重复添加 handler（多次 import / 热重载）
    if not any(
        isinstance(h, logging.FileHandler)
        and getattr(h, "baseFilename", "") == str(LOG_FILE)
        for h in logger.handlers
    ):
        logger.addHandler(handler)

    _configured = True
