"""Report CUDA support in the Python interpreter running this script."""

import sys

import torch
import onnxruntime as ort


if __name__ == "__main__":
    print("Python:", sys.executable)
    print(f"ONNX Runtime {ort.__version__} providers:", ort.get_available_providers())
    print(f"PyTorch {torch.__version__} CUDA available:", torch.cuda.is_available())
    print("CUDA version:", torch.version.cuda or "unavailable in this PyTorch build")
    print("cuDNN version:", torch.backends.cudnn.version() or "unavailable")
