# grocery-price-tracker
Open-source LLM-based grocery price comparison using weekly brochures

An open-source LLM-based system to extract and compare grocery prices
from weekly brochures (Lidl, Aldi, Kaufland).

## MVP goals
- Collect weekly offer brochures
- Extract product + price data using open-source LLMs
- Normalize prices (€/kg, €/L)
- Compare best offers across stores

## Tech stack
- Python + FastAPI
- SQLite / PostgreSQL
- Open-source LLMs (Ollama)
- Docker, Kubernetes, GitHub Actions