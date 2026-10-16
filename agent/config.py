# Model pinned to a dated snapshot so evaluation results are reproducible
MODEL = "gpt-5.4-mini-2026-03-17"

# Standard-tier prices in USD per 1M tokens – OpenAI pricing page, checked 13 Oct 2026
PRICE_IN_PER_M = 0.75    # USD per 1M input tokens – OpenAI pricing page, 13 Oct 2026
PRICE_OUT_PER_M = 4.50   # USD per 1M output tokens

MAX_STEPS = 6

# Cost guardrails (USD)
MAX_CASE_COST_USD = 0.01   # stop one case if it costs more than this (~5x a normal case)
MAX_RUN_COST_USD = 0.25    # stop the whole eval run if total spend passes this
