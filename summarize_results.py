from pathlib import Path
import pandas as pd


def markdown_table(df: pd.DataFrame) -> str:
    def cell(value) -> str:
        if pd.isna(value):
            return ""
        return str(value).replace("|", r"\|").replace("\r\n", "\n").replace("\n", "<br>")

    headers = [cell(column) for column in df.columns]
    rows = [[cell(value) for value in row] for row in df.itertuples(index=False, name=None)]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join(lines)


def main() -> None:
    summary_path = Path("out/summary.csv")
    if not summary_path.exists():
        raise SystemExit("Missing out/summary.csv. Run backtest_stage1.py first.")

    df = pd.read_csv(summary_path)
    passed = df[df["STAGE1"].astype(str).str.upper() == "PASS"]

    print("=== Stage 1 Summary ===")
    print(df.to_string(index=False))
    print(f"Passed runs: {len(passed)} / {len(df)}")

    report_path = Path("out/stage1_report.md")
    lines = [
        "# Stage 1 Backtest Report",
        "",
        f"- Total runs: {len(df)}",
        f"- Passed runs: {len(passed)}",
        f"- Verdict: {'ADVANCE_CANDIDATE' if len(passed) > 0 else 'HOLD_STAGE_1'}",
        "",
        markdown_table(df),
        "",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {report_path}")


if __name__ == "__main__":
    main()
