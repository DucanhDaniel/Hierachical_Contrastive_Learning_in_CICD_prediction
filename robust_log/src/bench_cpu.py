"""Đo thời gian một lượt đọc trên CPU của các encoder ứng viên (trọng số gốc, chưa fine-tune; không chạy mã tải về)."""
import sys, time
import torch
from transformers import AutoModel, AutoTokenizer
torch.set_num_threads(4)
for name in sys.argv[1:]:
    try:
        tok = AutoTokenizer.from_pretrained(name)
        m = AutoModel.from_pretrained(name, dtype=torch.float32, attn_implementation="sdpa").eval()
    except Exception as e:
        print(name, "LỖI", type(e).__name__, str(e)[:160], flush=True)
        continue
    q = torch.ao.quantization.quantize_dynamic(m, {torch.nn.Linear}, dtype=torch.qint8)
    n = sum(p.numel() for p in m.parameters()) / 1e6
    for L in (1024, 2048, 4096):
        x = torch.randint(1000, 20000, (1, L))
        out = []
        for net in (m, q):
            ts = []
            with torch.inference_mode():
                for _ in range(4):
                    t = time.perf_counter(); net(input_ids=x, attention_mask=torch.ones_like(x)); ts.append(time.perf_counter() - t)
            out.append(sorted(ts[1:])[1])
        print(f"{name:45s} {n:6.1f}M  {L:5d} token  fp32 {out[0]:6.2f}s  int8 {out[1]:6.2f}s", flush=True)
