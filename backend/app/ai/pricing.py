"""List prices of the models ProfPilot uses, for cost estimates in the logs (never billing).

US dollars per million tokens: input, cached input (read from the prompt cache), cache write, output. Update
them when OpenAI's prices change; a model missing here makes the estimate unknown rather than wrong.
"""

PRICES: dict[str, tuple[float, float, float, float]] = {
    # input, cached input (0.05x), cache write (1.25x), output
    "gpt-6.1-sol": (2.00, 0.10, 2.50, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.125, 0.50),
    "text-embedding-3-small": (0.02, 0.02, 0.02, 0.0),
}


def estimate_cost(by_model: dict[str, list[int]]) -> float | None:
    """The cost of tokens by model ([input, cached, cache writes, output] each), or None if a price is unknown."""
    total = 0.0
    for model, (input_tokens, cached, written, output) in by_model.items():
        price = PRICES.get(model)
        if price is None:
            return None
        uncached = max(0, input_tokens - cached - written)
        total += (uncached * price[0] + cached * price[1] + written * price[2] + output * price[3]) / 1_000_000
    return total
