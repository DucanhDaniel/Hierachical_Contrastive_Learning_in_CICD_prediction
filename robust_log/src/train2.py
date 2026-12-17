"""Tầng 2: encoder nhỏ đọc phần log đã rút, trả loại lỗi + dòng bằng chứng.

    python train2.py --data D --out O --head ce|match [--pretrain 2] [--epochs 3] [--smoke]

Mỗi dòng log có một vector (trung bình token) -> điểm dòng; vector của log = tổng các dòng theo softmax(điểm dòng), nên
nhãn được tính từ chính các dòng được chọn làm bằng chứng.
  head ce     lớp tuyến tính trên tập nhãn cố định
  head match  so vector log với vector câu mô tả nhãn (cùng encoder)
  --pretrain  số epoch học khớp log <-> "workflow / job / bước fail" (log GitHub đa ngôn ngữ, không cần nhãn)
Chọn epoch theo fold 0 (repo khác, nhãn quy tắc). Dòng bằng chứng đo trên 8 repo Travis ngoài tập test. Tập test chỉ được dự đoán, không có nhãn ở đây.
Trọng số EV_W, dòng do quy tắc chỉ ra (RULE_W) và nhiệt độ là tự đặt.
"""
import argparse
import gzip
import hashlib
import json
import random
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

DESC = {"compile": "compilation or syntax error in source code", "testfailure": "unit test failure",
        "itestfailure": "integration or end-to-end test failure", "quality": "lint, formatting or static analysis violation",
        "dependency": "missing library or dependency version conflict", "buildconfig": "wrong build script or build configuration",
        "doc": "documentation generation error", "license": "license header or license policy violation",
        "compatibility": "API or binary compatibility break", "network": "network, download or remote service error",
        "crash": "out of memory, timeout or crashed process", "git": "git checkout, merge or push error",
        "androidsdk": "Android SDK or emulator problem", "infra": "CI environment, credentials or container problem"}
EV_W, RULE_W = 0.5, 0.2


def load(p):
    if not Path(p).exists():
        return []
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f]


class Net(nn.Module):
    def __init__(self, name, n_leaf, head):
        super().__init__()
        self.enc = AutoModel.from_pretrained(name, attn_implementation="sdpa")
        d = self.enc.config.hidden_size
        self.line = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, 1))
        self.proj_log, self.proj_txt = nn.Linear(d, 256), nn.Linear(d, 256)
        self.tau = nn.Parameter(torch.tensor(2.5))
        self.cls = nn.Linear(d, n_leaf) if head == "ce" else None

    def logs(self, ids, mask, line):
        """line: chỉ số dòng của từng token (-1 = đệm). Trả vector log, điểm dòng (B, số dòng; -inf nếu không có)."""
        h = self.enc(input_ids=ids, attention_mask=mask).last_hidden_state.float()
        B, T, d = h.shape
        K = int(line.max()) + 1
        idx = line.clamp(min=0)
        w = (line >= 0).float()
        s = h.new_zeros(B, K, d).scatter_add_(1, idx[..., None].expand(-1, -1, d), h * w[..., None])
        c = h.new_zeros(B, K).scatter_add_(1, idx, w)
        v = s / c.clamp(min=1)[..., None]
        score = self.line(v).squeeze(-1).masked_fill(c == 0, -1e4)
        return (score.softmax(1)[..., None] * v).sum(1), score

    def texts(self, ids, mask):
        h = self.enc(input_ids=ids, attention_mask=mask).last_hidden_state.float()
        m = mask[..., None].float()
        return F.normalize(self.proj_txt((h * m).sum(1) / m.sum(1)), dim=-1)

    def sim(self, v, t):
        return F.normalize(self.proj_log(v), dim=-1) @ t.T * self.tau.exp().clamp(max=100)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="jhu-clsp/ettin-encoder-32m")
    ap.add_argument("--head", choices=["ce", "match"], default="ce")
    ap.add_argument("--pretrain", type=int, default=0)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--bs", type=int, default=16)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--max-len", type=int, default=2048)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--steps", type=int, default=0, help="giới hạn số bước mỗi epoch, để đo tốc độ")
    ap.add_argument("--weak", type=int, default=0, help="số lần lặp mỗi epoch của log GitHub có nhãn suy từ tên bước (weak.jsonl.gz); 0 = không dùng")
    ap.add_argument("--weak-test-max", type=int, default=0, help="tối đa số log nhãn test suy từ tên bước dùng để học (0 = không giới hạn); chọn theo thứ tự băm id")
    ap.add_argument("--eval", type=Path, help="chỉ đo bản model.pt này trên phần nhãn tên bước giữ riêng rồi thoát")
    ap.add_argument("--smoke", action="store_true")
    a = ap.parse_args()
    random.seed(a.seed), np.random.seed(a.seed), torch.manual_seed(a.seed)
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    bf16 = dev == "cuda" and torch.cuda.is_bf16_supported(including_emulation=False)   # T4 không có -> fp16 + scaler
    amp = torch.autocast(dev, dtype=torch.bfloat16 if bf16 or dev == "cpu" else torch.float16, enabled=dev == "cuda")
    scaler = torch.amp.GradScaler(dev, enabled=dev == "cuda" and not bf16)
    old, ch, gh, test = (load(a.data / f"{n}.jsonl.gz") for n in ("old", "chunks", "gh", "test"))
    day_du = {r["id"]: r for r in load(a.data / "relog.jsonl.gz")}      # có log đầy đủ thì thay bản trích ngắn
    old = [day_du.pop(r["id"], r) for r in old] + list(day_du.values())
    test_all = test
    if a.smoke:
        old, ch, gh, test = old[:80], ch[:40], gh[:48], test[:8]
        a.max_len, a.bs = 256, 8
    cnt = Counter(r["leaf"] for r in old)
    leaves = [l for l in DESC if cnt[l]]
    Y = {l: i for i, l in enumerate(leaves)}
    # split "test" của Travis là repo nằm trong 300 log kiểm tra: không học, không dùng để chọn epoch
    cam = {r["repo"].lower() for r in test_all}
    ch = [r for r in ch if r["split"] == "train" and r["repo"].lower() not in cam]
    old, gh = ([r for r in x if r["repo"].lower() not in cam] for x in (old, gh))
    giu = set(sorted({r["repo"] for r in ch}, key=lambda x: hashlib.md5(x.encode()).hexdigest())[:8])   # 8 repo Travis để đo (tự đặt)
    tr = [r for r in old if r["fold"] != 0] + [{**r, "human": 1} for r in ch if r["repo"] not in giu]
    va, vl = [r for r in old if r["fold"] == 0], [r for r in ch if r["repo"] in giu]
    print(f"học {len(tr)}, khớp tên bước {len(gh) if a.pretrain else 0}, đo {len(va)} + {len(vl)} Travis, lá {leaves}", flush=True)
    g = {r["id"]: r for r in gh}
    wk = [{**g[w["id"]], "weak": w["weak"], "hold": w["hold"]} for w in load(a.data / "weak.jsonl.gz") if w["id"] in g and all(x in Y for x in w["weak"])]
    wh = [r for r in wk if r["hold"]]                       # repo giữ riêng, không học
    wt = [r for r in wk if not r["hold"]]
    if a.weak_test_max:
        bo = {r["id"] for r in [r for r in wt if len(r["weak"]) > 1][a.weak_test_max:]}
        wt = [r for r in wt if r["id"] not in bo]
    if a.pretrain:
        giu_gh = {r["repo"] for r in wh}
        gh = [r for r in gh if r["repo"] not in giu_gh]
    print(f"nhãn tên bước: học {len(wt)} x{a.weak}, giữ riêng {len(wh)}", flush=True)
    tr += [dict(r) for r in wt for _ in range(a.weak)]
    tok = AutoTokenizer.from_pretrained(a.model)
    net = Net(a.model, len(leaves), a.head).to(dev)

    def enc_log(r, aug=False):
        if "tk" not in r:
            r["tk"] = [t[:200] or [tok.unk_token_id or 0] for t in tok([x + "\n" for x in r["text"]], add_special_tokens=False)["input_ids"]]
        L, order = r["tk"], list(range(len(r["tk"])))
        tot = sum(map(len, L))
        if tot > a.max_len - 2:                      # quá dài: bỏ dòng điểm tầng 1 thấp nhất
            for i in sorted(order, key=lambda i: r["s1"][i]):
                if tot <= a.max_len - 2:
                    break
                order.remove(i)
                tot -= len(L[i])
        ids, ln = [tok.cls_token_id], [-1]
        for i in order:
            t = L[i]
            if aug and random.random() < 0.15:       # che ngẫu nhiên vài token để bớt học vẹt tên công cụ/đường dẫn
                t = [tok.mask_token_id if random.random() < 0.3 else x for x in t]
            ids += t
            ln += [i] * len(t)
        return ids + [tok.sep_token_id], ln + [-1], set(order)

    def batch(rows, aug=False):
        e = [enc_log(r, aug) for r in rows]
        T = max(len(x[0]) for x in e)
        pad = lambda k, v: torch.tensor([x[k] + [v] * (T - len(x[k])) for x in e], device=dev)
        ids = pad(0, tok.pad_token_id)
        return ids, (ids != tok.pad_token_id).long(), pad(1, -1), [x[2] for x in e]

    def texts(ss):
        e = tok(ss, padding=True, truncation=True, max_length=48, return_tensors="pt").to(dev)
        return net.texts(e["input_ids"], e["attention_mask"])

    def logits(v):
        return net.cls(v) if a.head == "ce" else net.sim(v, texts([DESC[l] for l in leaves]))

    def line_loss(score, rows, kept):
        ls = []
        for k, r in enumerate(rows):
            g = [i for i in r["ev"] if i in kept[k]]
            if g:
                ls.append((1.0 if r.get("human") else RULE_W) * -torch.logsumexp(score[k].log_softmax(0)[g], 0))
        return torch.stack(ls).sum() / len(rows) if ls else score.sum() * 0

    def order(rows, bs):
        """Trộn, gom log cùng độ dài trong từng khối 50 lô cho đỡ phần đệm."""
        rows = random.sample(rows, len(rows))
        out = []
        for i in range(0, len(rows), bs * 50):
            b = sorted(rows[i:i + bs * 50], key=lambda r: sum(map(len, r["text"])))
            out += [b[j:j + bs] for j in range(0, len(b), bs)]
        return random.sample(out, len(out))

    def run(name, n_ep, steps_all, loss_of, after=None):
        steps_of = (lambda: steps_all()[:a.steps]) if a.steps else steps_all
        print(f"{name}: đủ dữ liệu là {len(steps_all())} bước/epoch", flush=True)
        total = n_ep * len(steps_of())
        opt = torch.optim.AdamW(net.parameters(), lr=a.lr, weight_decay=0.01)
        sch = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min((s + 1) / max(total * .06, 1), max(0.0, (total - s) / total)))
        for ep in range(n_ep):
            net.train()
            t, acc = time.time(), []
            for k, rows in enumerate(steps_of()):
                with amp:
                    loss = loss_of(rows)
                opt.zero_grad()
                scaler.scale(loss).backward()
                scaler.unscale_(opt)
                nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                scaler.step(opt)
                scaler.update()
                sch.step()
                acc.append(loss.item())
                if k % 200 == 0:
                    print(f"  {name} ep{ep} bước {k} loss {np.mean(acc[-200:]):.3f} {time.time() - t:.0f}s", flush=True)
            if dev == "cuda":
                print(f"  bộ nhớ GPU cao nhất {torch.cuda.max_memory_allocated() / 2**30:.1f} GB", flush=True)
            print(f"{name} ep{ep} xong, loss {np.mean(acc):.3f}, {time.time() - t:.0f}s", flush=True)
            if after:
                after(ep)

    if a.pretrain:
        for r in gh:
            r["t"] = " / ".join(x for x in (r["workflow"], r["job"], r["step"]) if x)[:200]
            r["key"] = r["step"].lower().strip()

        def con(rows):
            v, _ = net.logs(*batch(rows, True)[:3])
            s = net.sim(v, texts([r["t"] for r in rows]))
            same = torch.tensor([[x["key"] == y["key"] and i != j for j, y in enumerate(rows)] for i, x in enumerate(rows)], device=dev)
            s, y = s.masked_fill(same, -1e4), torch.arange(len(rows), device=dev)   # cùng tên bước: không coi là cặp sai
            return (F.cross_entropy(s, y) + F.cross_entropy(s.T, y)) / 2
        run("khớp tên bước", a.pretrain, lambda: [b for b in order(gh, a.bs * 2) if len(b) > 1], con)

    freq = np.array([cnt[l] for l in leaves], float)
    cw = torch.tensor((freq.mean() / freq) ** 0.5, dtype=torch.float32, device=dev)

    def sup(rows):
        ids, m, ln, kept = batch(rows, True)
        v, sc = net.logs(ids, m, ln)
        k = [i for i, r in enumerate(rows) if r.get("leaf") in Y]
        loss = EV_W * line_loss(sc, rows, kept)
        if k:
            loss = loss + F.cross_entropy(logits(v[k]), torch.tensor([Y[rows[i]["leaf"]] for i in k], device=dev), weight=cw)
        k = [i for i, r in enumerate(rows) if r.get("weak")]
        if k:                                              # đúng nếu rơi vào một trong các loại được chấp nhận
            lp = logits(v[k]).float().log_softmax(1)
            loss = loss + torch.stack([-torch.logsumexp(lp[j, [Y[x] for x in rows[i]["weak"]]], 0) for j, i in enumerate(k)]).sum() / len(rows)
        return loss

    @torch.no_grad()
    def predict(rows):
        net.eval()
        out = {}
        for i in range(0, len(rows), a.bs):
            b = rows[i:i + a.bs]
            with amp:
                ids, m, ln, _ = batch(b)
                v, sc = net.logs(ids, m, ln)
                p = logits(v).float().softmax(1).cpu().numpy()
            w = sc.softmax(1).cpu().numpy()
            for k, r in enumerate(b):
                o = np.argsort(-w[k])[:10]
                out[r["id"]] = {"p": [round(float(x), 5) for x in p[k]], "k": [int(x) for x in o if x < len(r["no"])],
                                "lines": [r["no"][x] for x in o if x < len(r["no"])], "w": [round(float(w[k][x]), 4) for x in o]}
        return out

    best, a_out = [-1], a.out
    a_out.mkdir(parents=True, exist_ok=True)

    def weak_acc():
        P, c = predict(wh), {}
        for r in wh:
            c.setdefault("test" if len(r["weak"]) > 1 else r["weak"][0], []).append(leaves[int(np.argmax(P[r["id"]]["p"]))] in r["weak"])
        return {"weak_acc": float(np.mean(sum(c.values(), []))), "weak_tb_loại": float(np.mean([np.mean(x) for x in c.values()])),
                **{k: f"{sum(x)}/{len(x)}" for k, x in c.items()}}

    if a.eval:
        net.load_state_dict({k: v.float() if v.is_floating_point() else v for k, v in torch.load(a.eval, map_location=dev).items()})
        print("MỐC " + json.dumps(weak_acc(), ensure_ascii=False), flush=True)
        return

    def check(ep):
        from sklearn.metrics import f1_score
        P = predict(va)
        y, q = [Y[r["leaf"]] for r in va], [int(np.argmax(P[r["id"]]["p"])) for r in va]
        L = predict(vl)
        top = lambda n: float(np.mean([bool(set(L[r["id"]]["k"][:n]) & set(r["ev"])) for r in vl])) if vl else 0
        res = {"ep": ep, "fold0_acc": float(np.mean(np.array(y) == q)), "fold0_f1": float(f1_score(y, q, average="macro", zero_division=0)),
               "travis_top1": top(1), "travis_top3": top(3), **(weak_acc() if wh else {})}
        print(json.dumps(res, ensure_ascii=False), flush=True)
        score = res["fold0_f1"] + res["travis_top1"]
        if score > best[0]:
            best[0] = score
            json.dump({"leaves": leaves, "res": res, "args": {k: str(v) for k, v in vars(a).items()}, "test": predict(test)},
                      open(a_out / "pred.json", "w"))
            torch.save({k: v.half() if v.is_floating_point() else v for k, v in net.state_dict().items()}, a_out / "model.pt")
    run("phân loại", a.epochs, lambda: order(tr, a.bs), sup, check)


if __name__ == "__main__":
    main()
