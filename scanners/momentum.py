"""One scanner = one file with signals(panel) and score(panel). Copy this for new scanners."""
import config as C

def screen(p):
    return ((p.close > p.ema50) & (p.close > p.ema200) & (p.sma50 > p.sma200)
         & (p.perf3m > 15) & (p.vol1w > 100_000) & (p.close > 20)
         & p.from_ath.between(0, 30) & (p.turnover > 100_000_000))
def signals(p):
    s = screen(p)
    # Market cap > 500 Cr comes from the universe list; Fyers history has no market cap.
    if C.REQUIRE_PIVOTS: s &= p.above_both
    if C.REQUIRE_SECTOR: s &= p.sector_growing
    return s

def score(p):
    return (30 * p.rs_rank + 20 * p.sector_growing
            + p.cpr_rel.map({"Higher Value": 15, "Overlap Higher": 8}).fillna(0)
            + p.cpr_type.map({"Narrow": 15, "Normal": 7}).fillna(0)
            + 10 * (p.from_ath < 10) + 10 * (p.vol_x > 1.2)).round(1)
