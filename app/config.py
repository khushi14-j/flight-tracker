import os

from dotenv import load_dotenv

load_dotenv()  # reads .env from the project folder; real environment variables take precedence

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./flight_tracker.db")
if os.getenv("USE_PROD_DB") == "1":  # run local commands against the online database
    DATABASE_URL = os.environ["PROD_DATABASE_URL"]
FLIGHT_PROVIDER = os.getenv("FLIGHT_PROVIDER", "fake")
MONTHLY_API_BUDGET = int(os.getenv("MONTHLY_API_BUDGET", "100"))
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY", "")  # enables the Air Scraper fallback
AIRSCRAPER_MONTHLY_BUDGET = int(os.getenv("AIRSCRAPER_MONTHLY_BUDGET", "20"))
