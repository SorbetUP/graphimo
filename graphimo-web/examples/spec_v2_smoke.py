"""Small, disposable Graphimo project for real UI acceptance smoke tests."""

# graphimo:node
def source_value(seed: int = 41) -> int:
    return seed


# graphimo:node
def add_one(value: int) -> int:
    return value + 1


if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance a1000001
    source_result = source_value(seed=41)
    # graphimo:instance b2000002
    incremented = add_one(value=source_result)
    pass
    # graphimo:end
