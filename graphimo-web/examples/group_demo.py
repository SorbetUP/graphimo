# graphimo:node
from groups.preprocessing import preprocess

# graphimo:node
def generate():
    return [1,2,3,4,5]

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1111bbbb
    g_generate_1111bbbb = generate()
    # graphimo:instance 2222bbbb
    g_preprocess_2222bbbb = preprocess(values=g_generate_1111bbbb)
    pass
    # graphimo:end
