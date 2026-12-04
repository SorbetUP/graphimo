"""Reusable group as ordinary Python functions."""
# graphimo:node
def center(values):
    mean=sum(values)/len(values)
    return [v-mean for v in values]

# graphimo:node
def scale(values, factor: float = 2.0):
    return [v*factor for v in values]

# graphimo:node
def preprocess(values, factor: float = 2.0):
    centered=center(values)
    result=scale(centered,factor)
    return result
