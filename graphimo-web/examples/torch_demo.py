"""Optional PyTorch example. Install torch in the same environment first."""
# graphimo:node
def make_dataset(samples: int = 128):
    import torch
    rng=torch.Generator().manual_seed(7)
    x=torch.randn(samples,4,generator=rng)
    y=x.sum(dim=1,keepdim=True)
    return x,y

# graphimo:node
def train(x, y, epochs: int = 30, lr: float = 0.1):
    import torch
    torch.manual_seed(7)
    model=torch.nn.Linear(4,1)
    opt=torch.optim.SGD(model.parameters(),lr=lr)
    for step in range(epochs):
        opt.zero_grad()
        loss=torch.nn.functional.mse_loss(model(x),y)
        loss.backward();opt.step()
        if step%5==0: print(f'Epoch {step+1}: {loss.item():.4f}')
    return model

# graphimo:node
def evaluate(model,x,y) -> float:
    import torch
    with torch.no_grad(): return torch.nn.functional.mse_loss(model(x),y).item()

if __name__ == '__main__':
    # graphimo:run
    # graphimo:instance 1111aaaa
    g_make_dataset_1111aaaa = make_dataset()
    # graphimo:instance 2222aaaa
    g_train_2222aaaa = train(x=g_make_dataset_1111aaaa[0], y=g_make_dataset_1111aaaa[1])
    # graphimo:instance 3333aaaa
    g_evaluate_3333aaaa = evaluate(model=g_train_2222aaaa, x=g_make_dataset_1111aaaa[0], y=g_make_dataset_1111aaaa[1])
    pass
    # graphimo:end
