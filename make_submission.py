"""Файл ответа одной командой: python make_submission.py --stage 2 --team alpha"""
import argparse
import re
import zipfile
from pathlib import Path

from antifraud import pipeline


def pack(team: str, answer: Path) -> Path:
    """Архив для жюри. Перечисляем файлы явно, чтобы ключи из .env и данные туда не попали."""
    files = [answer, *map(Path, ("solution.ipynb", "make_submission.py", "requirements.txt", "pytest.ini", ".env.example", "README.md", "CLAUDE.md", "complaints.csv"))]
    for d, mask in (("antifraud", "*.py"), ("web", "*"), ("web/api", "*.js"), ("tests", "*.py"), ("docs", "*.md"), ("demo", "*.cjs")):
        files += sorted(Path(d).glob(mask))
    out = Path(f"team_{team}.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if f.is_file():
                z.write(f, Path(f"team_{team}") / f)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--stage", type=int, default=1)
    ap.add_argument("--team", default="name", help="название команды для имени файла")
    ap.add_argument("--zip", action="store_true", help="собрать архив для сдачи")
    ap.add_argument("--root", default="data")
    a = ap.parse_args()
    if not re.fullmatch(r"[\w-]+", a.team):
        ap.error("в названии команды допустимы буквы, цифры, _ и -")
    if a.zip:
        nb = Path("solution.ipynb").read_text(encoding="utf-8")
        if f"STAGE = {a.stage} " not in nb or f'TEAM = \\"{a.team}\\"' not in nb:
            ap.error(f'сначала поставьте в solution.ipynb STAGE = {a.stage} и TEAM = "{a.team}", запустите все ячейки и сохраните')
    res = pipeline.run(a.stage, a.root)
    sub = pipeline.submission(res, a.stage, a.root)
    out = Path(f"team_{a.team}_stage{a.stage}.csv")
    sub.to_csv(out, index=False)
    cur = res.tx[res.tx["stage"] == a.stage]
    detail = Path("outputs") / f"details_stage{a.stage}.csv"
    detail.parent.mkdir(exist_ok=True)
    cur[["transaction_id", "timestamp", "client_id", "counterparty", "amount", "level", "scheme", "score", "is_fraud"]].to_csv(detail, index=False)
    print(f"{out}: {len(sub)} операций, помечено {sub['is_fraud'].sum()} ({sub['is_fraud'].mean():.2%})")
    print(f"{detail}: уровни риска и схемы")
    if a.zip:
        print(f"архив: {pack(a.team, out)}")


if __name__ == "__main__":
    main()
