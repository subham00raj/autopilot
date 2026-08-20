import logging
import os
import sys

class ColorFormatter(logging.Formatter):
    """Custom formatter to add colors to log messages based on their level."""
    BLUE = "\033[94m"
    RED = "\033[91m"
    RESET = "\033[0m"

    COLORS = {
        logging.DEBUG: BLUE,
        logging.INFO: BLUE,
        logging.WARNING: RED,
        logging.ERROR: RED,
        logging.CRITICAL: RED,
    }

    def format(self, record):
        color = self.COLORS.get(record.levelno, self.RESET)
        # Apply the color to the entire log message
        log_fmt = f"{color}%(asctime)s - %(name)s - %(levelname)s - %(message)s{self.RESET}"
        formatter = logging.Formatter(log_fmt)
        return formatter.format(record)

_LOG_FILE_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "logs", "agentx.log"))
os.makedirs(os.path.dirname(_LOG_FILE_PATH), exist_ok=True)

def disable_console_logging():
    """Removes all console StreamHandlers across all existing loggers so only file logs remain."""
    for name in logging.root.manager.loggerDict:
        l = logging.getLogger(name)
        for h in list(l.handlers):
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
                l.removeHandler(h)

def get_logger(name: str) -> logging.Logger:
    """
    Returns a configured logger instance writing cleanly to `logs/agentx.log`.
    Console logging is enabled by default, but can be disabled by setting CONSOLE_LOGS=false.
    """
    logger = logging.getLogger(name)
    
    if not logger.handlers:
        log_level_str = os.getenv("LOG_LEVEL", "INFO").upper()
        log_level = getattr(logging, log_level_str, logging.INFO)
        logger.setLevel(log_level)
        
        # File handler (Always active - keeps clean record in logs/agentx.log)
        fh = logging.FileHandler(_LOG_FILE_PATH, encoding="utf-8")
        fh.setLevel(log_level)
        fh_fmt = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
        fh.setFormatter(fh_fmt)
        logger.addHandler(fh)
        
        # Console handler (Enabled by default)
        if os.getenv("CONSOLE_LOGS", "true").lower() != "false":
            ch = logging.StreamHandler(sys.stdout)
            ch.setLevel(log_level)
            ch.setFormatter(ColorFormatter())
            logger.addHandler(ch)
        
    return logger
