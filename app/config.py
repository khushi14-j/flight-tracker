import os

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./flight_tracker.db")
FLIGHT_PROVIDER = os.getenv("FLIGHT_PROVIDER", "fake")
MONTHLY_API_BUDGET = int(os.getenv("MONTHLY_API_BUDGET", "100"))
