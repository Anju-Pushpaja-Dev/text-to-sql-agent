"""Central settings. Everything that can change lives in .env, not in code."""
import os

from dotenv import load_dotenv

load_dotenv()

MODEL_PROVIDER = os.getenv("MODEL_PROVIDER", "google_genai")
MODEL_NAME = os.getenv("MODEL_NAME", "")
LLM_REQUESTS_PER_MINUTE = float(os.getenv("LLM_REQUESTS_PER_MINUTE", "8"))

DATABASE_URL_ADMIN = os.getenv("DATABASE_URL_ADMIN", "")
DATABASE_URL_READONLY = os.getenv("DATABASE_URL_READONLY", "")

# The dataset is a frozen snapshot, so "last month" needs a fixed "today".
REFERENCE_DATE = os.getenv("REFERENCE_DATE", "")

# Tables the agent may read. The validator rejects everything else.
ALLOWED_TABLES = {
    "distribution_centers",
    "products",
    "users",
    "orders",
    "order_items",
    "inventory_items",
}

ROW_LIMIT = 200            # most rows a query may return
MAX_CORRECTIONS = 2        # correction attempts after a failed query
STATEMENT_TIMEOUT_MS = 15000


def sqlalchemy_url(url: str) -> str:
    """Neon gives 'postgresql://...'. SQLAlchemy needs the driver named too."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url