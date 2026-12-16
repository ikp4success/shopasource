import datetime
import decimal
import json
import logging
import os
import sys
import threading

import coloredlogs

local = threading.local()
logger = logging.getLogger(__name__)


def get_config(env=None):
    env = env or os.getenv("ENV_CONFIGURATION", "debug")
    try:
        with open("configs/{}.json".format(env)) as file:
            return json.load(file)
    except FileNotFoundError:
        # Not an error - configs/*.json is optional and gitignored; a
        # deployment configured purely through env vars (e.g. render.yaml)
        # will never have one, and that's the expected setup.
        logger.info(f"No configs/{env}.json found, using environment variables only.")
    return {}


def safe_int(num_str):
    try:
        return int(num_str)
    except Exception:
        return None


class Config:
    SKIP_SENTRY = os.environ.get("SKIP_SENTRY", False)
    ENV_CONFIGURATION = os.environ.get("ENV_CONFIGURATION")
    SET_LOG_LEVEL = os.environ.get("SET_LOG_LEVEL", "WARNING").upper()
    API_KEY = os.environ.get("API_KEY")
    LLM_PROVIDER = os.environ.get("LLM_PROVIDER")
    ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
    ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL")
    OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
    OPENAI_MODEL = os.environ.get("OPENAI_MODEL")
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL")
    DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY")
    DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL")
    GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
    GROQ_MODEL = os.environ.get("GROQ_MODEL")
    MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY")
    MISTRAL_MODEL = os.environ.get("MISTRAL_MODEL")
    DATABASE_URL = os.environ.get("DATABASE_URL")
    SENTRY_DSN = os.environ.get("SENTRY_DSN")
    API_MAX_USAGE = int(os.environ.get("API_MAX_USAGE", 100))
    API_MAX_USAGE_DAYS = int(os.environ.get("API_MAX_USAGE_DAYS", 2))
    SHOP_CACHE_MAX_EXPIRY_TIME = int(os.environ.get("SHOP_CACHE_MAX_EXPIRY_TIME", 3))
    # Each concurrent shop is a full `scrapy crawl` subprocess (a fresh Python +
    # Scrapy/Twisted interpreter), and each browser_fetch shop on top of that is a
    # real headless Chromium process - both add up fast on a small instance, so
    # these default conservatively rather than for throughput. Raise them via env
    # var on a host with real memory to spare.
    MAX_CONCURRENT_SHOPS = int(os.environ.get("MAX_CONCURRENT_SHOPS", 4))
    MAX_CONCURRENT_BROWSER_SHOPS = int(
        os.environ.get("MAX_CONCURRENT_BROWSER_SHOPS", 1)
    )
    # Browser used by use_browser_fetch spiders: "chrome" (Playwright + installed
    # Google Chrome) or "firefox" (Selenium + geckodriver + installed Firefox). Firefox
    # is for hosts where current Chrome won't launch, e.g. macOS 12.
    BROWSER_FETCH_ENGINE = os.environ.get("BROWSER_FETCH_ENGINE", "chrome")
    # SQLAlchemy connection pool - keep well under managed Postgres providers'
    # (Render's free tier included) connection caps, and under what a single small
    # instance actually needs; a couple hundred pooled connections was never
    # realistic for this app's traffic.
    DB_POOL_SIZE = int(os.environ.get("DB_POOL_SIZE", 5))
    DB_MAX_OVERFLOW = int(os.environ.get("DB_MAX_OVERFLOW", 5))
    SHOP_CACHE_LOOKUP_SET = os.environ.get("SHOP_CACHE_LOOKUP_SET", True)
    SUPER_USER = os.environ.get("SUPER_USER")
    SAVE_TO_DB = os.environ.get("SAVE_TO_DB")
    bool_envs = ["SAVE_TO_DB", "SUPER_USER", "SHOP_CACHE_LOOKUP_SET", "SKIP_SENTRY"]

    def apply_config_variables(self, config):
        for k, v in config.items():
            # variables set in config takes precedence over environ variables.
            setattr(self, k, v)

    def convert_bool_integers_to_bool(self):
        # converts integer used as bool in env variables or config
        for env in self.bool_envs:
            env_v = safe_int(getattr(self, env))  # handle's '1', '0'
            if env_v is not None:
                if env_v == 1:
                    setattr(self, env, True)
                else:
                    setattr(self, env, False)

    def apply_fallback(self):
        if self.ENV_CONFIGURATION == "debug":
            if not self.DATABASE_URL:
                self.DATABASE_URL = f"postgresql://{os.environ['DB_USER']}:{os.environ['DB_PASS']}@{os.environ['DB_DOMAIN']}:{os.environ['DB_PORT']}/{os.environ['DB_NAME']}"
        elif not self.ENV_CONFIGURATION:
            raise Exception("ENV_CONFIGURATION is required.")
        if not self.DATABASE_URL:
            logger.warning("DATABASE_URL is required.")
        elif self.DATABASE_URL.startswith("postgres://"):
            # https://docs.sqlalchemy.org/en/14/changelog/changelog_14.html#change-3687655465c25a39b968b4f5f6e9170b
            self.DATABASE_URL = self.DATABASE_URL.replace(
                "postgres://", "postgresql://"
            )
        if not self.SKIP_SENTRY and not self.SENTRY_DSN:
            logger.warning("SENTRY_DSN is not set, skipping sentry.")
            self.SKIP_SENTRY = True
        if not self.API_KEY:
            logger.warning("API_KEY is not set, using default.")

    def config_display(self):
        display = ""
        for k in vars(self).keys():
            value = getattr(self, k)
            if any(
                secret in k
                for secret in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DSN", "URL")
            ):
                value = "[configured]" if value else "[not configured]"
            display += f"{k}: {value}\n"
        print(display)

    def load_config(self):
        config = get_config()
        self.apply_config_variables(config)
        self.convert_bool_integers_to_bool()
        self.apply_fallback()
        self.config_display()

    def __init__(self):
        self.load_config()

    def intialize_sentry(self):
        if not self.SKIP_SENTRY:
            from sentry_sdk import init

            return init(config.SENTRY_DSN)


def generate_key():
    import uuid

    return str(uuid.uuid1()).replace("-", "").lower()


def get_sys_args_kwargs():
    args_lst = []
    kwargs_dict = {}
    for arg in sys.argv:
        if "=" in arg:
            arg = arg.split("=")
            kwargs_dict[arg[0]] = arg[1]
        else:
            args_lst.append(arg)
    return args_lst, kwargs_dict


class CustomEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, decimal.Decimal):
            return float(obj)
        if isinstance(obj, (datetime.datetime, datetime.date, datetime.time)):
            return obj.isoformat()
        elif isinstance(obj, datetime.timedelta):
            return (datetime.datetime.min + obj).time().isoformat()
        return super(CustomEncoder, self).default(obj)


try:
    config = local.config
except AttributeError:
    config = Config()
    local.config = config


def get_logger(name):
    logger = logging.getLogger(name)
    logging.basicConfig()
    logging.getLogger().setLevel(getattr(logging, config.SET_LOG_LEVEL))
    coloredlogs.install(level=config.SET_LOG_LEVEL)
    return logger
