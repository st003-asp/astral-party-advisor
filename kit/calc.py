#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""アストラルパーティー戦闘の確率計算（標準ライブラリのみ、どこでも動く）。

本家 astral-party-advisor の combat.py のモデルを、Muse が単独で
実行できる形に縮約したもの。モデル（knowledge/rules.md 準拠）:
  攻撃合計 = 攻撃力 + 1D6 + 攻撃カードの上昇値
  防御合計 = 防御力 + 1D6 + 防御カードの上昇値
  ダメージ = max(0, max(1, 攻撃合計 - 防御合計) + 被ダメ補正 - 軽減)
  撃破率   = P(ダメージ >= 敵HP)

バトルカード（上昇値は一様乱数）:
  中: コスト1, +1〜3 / 大: コスト2, +1〜6 / 特大: コスト3, +1〜10
  シャドウ: コスト2, +3固定・反撃無効 / 会心: コスト3, +6・最終攻撃値×1.5(切捨)
  チャージ: コスト5, +5 / 咆哮: コスト3, +4・反撃無効 / 名刀: コスト4, +1〜20
  カスタムは lo-hi 形式（例 2-5）でも指定できる。防御カードも同じ名前体系。
コスト上限 = スターレベル0:3, 1:4, 2:5, 3:6

使い方:
  python3 calc.py attack --atk 5 --edef 1 --ehp 7
  python3 calc.py attack --atk 5 --edef 1 --ehp 7 --cards 大
  python3 calc.py options --atk 5 --edef 1 --ehp 7 --hand 中,大,大 --star 0
  python3 calc.py defend --eatk 8 --mydef 3 --myhp 9 --guards 特大
  python3 calc.py defend --eatk 8 --mydef 3 --myhp 9 --mode dodge --edie 4
"""
import argparse
import itertools
import json
from fractions import Fraction

CARDS = {
    "中": (1, 1, 3, False, 1.0),
    "大": (2, 1, 6, False, 1.0),
    "特大": (3, 1, 10, False, 1.0),
    "シャドウ": (2, 3, 3, True, 1.0),
    "会心": (3, 6, 6, False, 1.5),
    "チャージ": (5, 5, 5, False, 1.0),
    "咆哮": (3, 4, 4, True, 1.0),
    "名刀": (4, 1, 20, False, 1.0),
}
COST_LIMIT = (3, 4, 5, 6)


def parse_card(spec):
    """名前 or 'lo-hi' -> (cost, lo, hi, no_counter, mult)。名前の無いカスタムはコスト=ceil((hi)/3)目安ではなく0扱い（optionsでは使わない前提）。"""
    if spec in CARDS:
        return CARDS[spec]
    if "-" in spec:
        lo, hi = spec.split("-", 1)
        return (0, int(lo), int(hi), False, 1.0)
    v = int(spec)
    return (0, v, v, False, 1.0)


def card_rolls(specs):
    """カード列の (上昇値, 確率, 倍率) の組み合わせを列挙。"""
    combos = [(0, Fraction(1), 1.0)]
    for spec in specs:
        _, lo, hi, _, mult = parse_card(spec)
        nxt = []
        for base, p, m in combos:
            for v in range(lo, hi + 1):
                nxt.append((base + v, p * Fraction(1, hi - lo + 1), m * mult))
        combos = nxt
    return combos


def attack_dist(atk, edef, specs=(), bonus=0, reduction=0):
    dist = {}
    for cv, cp, mult in card_rolls(specs):
        for a in range(1, 7):
            total = atk + a + cv
            if mult != 1.0:
                total = int(total * mult)
            for d in range(1, 7):
                dmg = max(0, max(1, total - (edef + d)) + bonus - reduction)
                dist[dmg] = dist.get(dmg, Fraction(0)) + cp * Fraction(1, 36)
    return dist


def summarize(dist, hp):
    p_kill = sum(p for dmg, p in dist.items() if dmg >= hp)
    exp = sum(dmg * p for dmg, p in dist.items())
    return {
        "kill_pct": round(float(p_kill) * 100, 1),
        "expected_damage": round(float(exp), 2),
        "min_damage": min(dist),
        "max_damage": max(dist),
    }


def cmd_attack(args):
    specs = [s for s in args.cards.split(",") if s] if args.cards else []
    dist = attack_dist(args.atk, args.edef, specs, args.bonus, args.reduction)
    cost = sum(parse_card(s)[0] for s in specs)
    out = {"cards": specs, "cost": cost, **summarize(dist, args.ehp)}
    print(json.dumps(out, ensure_ascii=False))
    return out


def cmd_options(args):
    hand = [s for s in args.hand.split(",") if s] if args.hand else []
    limit = COST_LIMIT[max(0, min(args.star, 3))]
    results, seen = [], set()
    for r in range(len(hand) + 1):
        for idxs in itertools.combinations(range(len(hand)), r):
            specs = tuple(hand[i] for i in idxs)
            key = tuple(sorted(specs))
            if key in seen:
                continue
            seen.add(key)
            cost = sum(parse_card(s)[0] for s in specs)
            if cost > limit:
                continue
            dist = attack_dist(args.atk, args.edef, specs, args.bonus, args.reduction)
            results.append({"cards": list(specs), "cost": cost, **summarize(dist, args.ehp)})
    results.sort(key=lambda x: (x["cost"], -x["kill_pct"]))
    frontier = []
    for cand in results:
        dominated = any(
            o is not cand and o["cost"] <= cand["cost"]
            and o["kill_pct"] >= cand["kill_pct"] and o["expected_damage"] >= cand["expected_damage"]
            and (o["kill_pct"] > cand["kill_pct"] or o["expected_damage"] > cand["expected_damage"] or o["cost"] < cand["cost"])
            for o in results
        )
        if not dominated or not cand["cards"]:
            frontier.append(cand)
    print(json.dumps(frontier, ensure_ascii=False, indent=1))
    return frontier


def cmd_defend(args):
    if args.mode == "dodge":
        # 回避: 攻撃側の目より大きい目で成功（6には6で成功）。失敗時は防御0で攻撃合計をそのまま受ける
        need = 6 if args.edie == 6 else args.edie + 1
        p_succ = Fraction(7 - need, 6)
        dmg_fail = max(0, max(1, args.eatk + args.edie) + args.bonus)
        p_death = (1 - p_succ) if dmg_fail >= args.myhp else Fraction(0)
        out = {
            "mode": "dodge", "enemy_die": args.edie,
            "dodge_success_pct": round(float(p_succ) * 100, 1),
            "damage_on_fail": dmg_fail,
            "death_pct": round(float(p_death) * 100, 1),
            "expected_damage": round(float((1 - p_succ) * dmg_fail), 2),
        }
        print(json.dumps(out, ensure_ascii=False))
        return out
    specs = [s for s in args.guards.split(",") if s] if args.guards else []
    dist = {}
    for cv, cp, _ in card_rolls(specs):
        for e in range(1, 7):
            for m in range(1, 7):
                dmg = max(0, max(1, (args.eatk + e) - (args.mydef + m + cv)) + args.bonus)
                dist[dmg] = dist.get(dmg, Fraction(0)) + cp * Fraction(1, 36)
    p_death = sum(p for dmg, p in dist.items() if dmg >= args.myhp)
    exp = sum(dmg * p for dmg, p in dist.items())
    out = {
        "mode": "defend", "guards": specs,
        "death_pct": round(float(p_death) * 100, 1),
        "expected_damage": round(float(exp), 2),
        "max_damage": max(dist),
    }
    print(json.dumps(out, ensure_ascii=False))
    return out


def main():
    ap = argparse.ArgumentParser(description="アスパ戦闘の確率計算")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("attack")
    p.add_argument("--atk", type=int, required=True)
    p.add_argument("--edef", type=int, required=True)
    p.add_argument("--ehp", type=int, required=True)
    p.add_argument("--cards", default="")
    p.add_argument("--bonus", type=int, default=0)
    p.add_argument("--reduction", type=int, default=0)
    p.set_defaults(fn=cmd_attack)

    p = sub.add_parser("options")
    p.add_argument("--atk", type=int, required=True)
    p.add_argument("--edef", type=int, required=True)
    p.add_argument("--ehp", type=int, required=True)
    p.add_argument("--hand", default="")
    p.add_argument("--star", type=int, default=0)
    p.add_argument("--bonus", type=int, default=0)
    p.add_argument("--reduction", type=int, default=0)
    p.set_defaults(fn=cmd_options)

    p = sub.add_parser("defend")
    p.add_argument("--eatk", type=int, required=True)
    p.add_argument("--mydef", type=int, required=True)
    p.add_argument("--myhp", type=int, required=True)
    p.add_argument("--guards", default="")
    p.add_argument("--mode", choices=["defend", "dodge"], default="defend")
    p.add_argument("--edie", type=int, default=0, help="回避時: 攻撃側のダイス目（必須）")
    p.add_argument("--bonus", type=int, default=0)
    p.set_defaults(fn=cmd_defend)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
