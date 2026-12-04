"""Scientific output demo; requires pandas and matplotlib."""
# graphimo:node
def dataset(size: int = 20):
    import pandas as pd
    return pd.DataFrame({'step':range(size),'loss':[round(1/(i+1),4) for i in range(size)]})

# graphimo:node
def filter_rows(frame, threshold: float = 0.25):
    return frame[frame.loss <= threshold]

# graphimo:node
def chart(frame):
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(4.5,2.5))
    ax.plot(frame.step,frame.loss)
    ax.set(title='Loss',xlabel='Step');fig.tight_layout()
    return fig

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1111abcd
    g_dataset_1111abcd = dataset()
    # graphimo:instance 2222abcd
    g_filter_rows_2222abcd = filter_rows(frame=g_dataset_1111abcd)
    # graphimo:instance 3333abcd
    g_chart_3333abcd = chart(frame=g_filter_rows_2222abcd)
    pass
    # graphimo:end
