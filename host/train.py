# SPDX-License-Identifier: MIT
"""@package train
@brief Trains the small digit network of shave/src/net.c with PyTorch and
writes the weights in the order net.c expects.

Usage: train.py MNIST_FOLDER  (the four .gz files of MNIST)
Writes build/net/w.bin (weights), img.bin and lab.bin (test pictures and
labels) and torch.bin (PyTorch's outputs, for comparison).
"""

import gzip
import sys

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

folder = sys.argv[1]


def read_mnist(name, header):
    return np.frombuffer(gzip.open(folder + "/" + name + ".gz").read(), np.uint8, offset=header)


train_x = read_mnist("train-images-idx3", 16).reshape(-1, 1, 28, 28)
train_y = read_mnist("train-labels-idx1", 8)
test_x = read_mnist("t10k-images-idx3", 16).reshape(-1, 1, 28, 28)
test_y = read_mnist("t10k-labels-idx1", 8)
torch.manual_seed(1)


def to_tensor(a):
    return torch.from_numpy(a.copy()).float() / 256


class Net(nn.Module):
    """conv 5x5/2 (12) -> ReLU -> conv 3x3/2 (20) -> ReLU -> dense (10), channels last before the dense layer."""

    def __init__(self):
        super().__init__()
        self.conv1 = nn.Conv2d(1, 12, 5, 2, 2)
        self.conv2 = nn.Conv2d(12, 20, 3, 2, 1)
        self.dense = nn.Linear(980, 10)

    def forward(self, x, dropout=0):
        x = F.relu(self.conv2(F.relu(self.conv1(x)))).permute(0, 2, 3, 1).flatten(1)
        return self.dense(F.dropout(x, dropout, self.training))


net = Net()
EPOCHS = 10
BATCH = 128
x = to_tensor(train_x)
y = torch.from_numpy(train_y.copy()).long()
optimizer = torch.optim.Adam(net.parameters(), 2e-3)
scheduler = torch.optim.lr_scheduler.OneCycleLR(
    optimizer, 4e-3, total_steps=EPOCHS * (len(x) // BATCH)
)
for epoch in range(EPOCHS):
    net.train()
    perm = torch.randperm(len(x))
    for i in range(len(x) // BATCH):
        batch = perm[i * BATCH : i * BATCH + BATCH]
        # shift the pictures by up to 2 pixels
        dx, dy = np.random.default_rng(epoch * 9999 + i).integers(-2, 3, 2)
        loss = F.cross_entropy(net(torch.roll(x[batch], (int(dx), int(dy)), (2, 3)), 0.2), y[batch])
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        scheduler.step()
net.eval()
out = net(to_tensor(test_x)).detach().numpy()
print("torch: %d of 10000 test digits right" % (out.argmax(1) == test_y).sum())


def f32(p):
    return p.detach().numpy().astype("<f4")


dense = np.zeros((981, 12), "<f4")  # 980 inputs + bias, 10 outputs padded to 12
dense[:980, :10] = f32(net.dense.weight).T
dense[980, :10] = f32(net.dense.bias)
np.concatenate(
    [
        f32(net.conv1.weight).transpose(2, 3, 1, 0).ravel(),
        f32(net.conv1.bias),
        f32(net.conv2.weight).transpose(2, 3, 1, 0).ravel(),
        f32(net.conv2.bias),
        dense.ravel(),
    ]
).tofile("build/net/w.bin")
test_x.tofile("build/net/img.bin")
test_y.tofile("build/net/lab.bin")
out.astype("<f4").tofile("build/net/torch.bin")
