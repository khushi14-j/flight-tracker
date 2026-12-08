import os

from dotenv import load_dotenv

load_dotenv()  # reads .env from the project folder; real environment variables take precedence

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./flight_tracker.db")
FLIGHT_PROVIDER = os.getenv("FLIGHT_PROVIDER", "fake")
MONTHLY_API_BUDGET = int(os.getenv("MONTHLY_API_BUDGET", "100"))
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
