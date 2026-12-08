"""Clean WBES Italy 2019-2024 panel dataset."""
import re, sys, numpy as np, pandas as pd, pyreadstat
from pathlib import Path

SRC = Path(sys.argv[1]); OUT = Path(sys.argv[2]); OUT.mkdir(exist_ok=True)
NONRESP = {-9: "dont_know", -8: "refused", -7: "does_not_apply", -6: "special_-6",
           -5: "special_-5", -4: "special_-4"}
KEEP_NEG = {"idstd", "panelid", "id2019", "id2024", "wstrict", "wmedian", "wweak", "strata"}

def fix(s):
    """latin1-decoded UTF-8 -> proper text."""
    if not isinstance(s, str): return s
    try: return s.encode("latin1").decode("utf-8")
    except UnicodeError: return s

df, meta = pyreadstat.read_dta(SRC, encoding="latin1")
log = []
n0, k0 = df.shape
varlab = {c: fix(meta.column_names_to_labels.get(c) or "") for c in df}
vallab = {c: {v: fix(l) for v, l in d.items()} for c, d in meta.variable_value_labels.items()}

# 1. strings: fix encoding, trim, blank -> NaN
strcols = [c for c in df if df[c].map(lambda v: isinstance(v, str)).all()]
for c in strcols:
    df[c] = df[c].map(fix).str.replace(r"\s+", " ", regex=True).str.strip().replace("", None)
log.append(f"Fixed UTF-8 encoding + trimmed whitespace in {len(strcols)} text columns; blanks -> missing.")

# 2. numeric columns stored as object -> numeric
numcols = [c for c in df if c not in strcols]
for c in numcols: df[c] = pd.to_numeric(df[c], errors="coerce")
for c in ["a12"]:  # interviewer id stored as text
    df[c] = pd.to_numeric(df[c], errors="coerce"); numcols.append(c); strcols.remove(c)

# 3. drop empty columns
empty = [c for c in df if df[c].isna().all()]
df = df.drop(columns=empty)
numcols = [c for c in numcols if c not in empty]; strcols = [c for c in strcols if c not in empty]
log.append(f"Dropped {len(empty)} fully-empty columns: {', '.join(empty)}.")
const = [c for c in df if df[c].nunique(dropna=True) == 1 and df[c].notna().all()]
log.append(f"Constant columns kept (country/language identifiers): {', '.join(const)}.")

# 4. survey non-response codes (-4..-9) -> NaN, keep record in *_code columns summary
codes = {}
for c in numcols:
    if c in KEEP_NEG: continue
    m = df[c].isin(NONRESP.keys())
    if m.any():
        codes[c] = df[c].where(m)
        df.loc[m, c] = np.nan
codes_df = pd.DataFrame(codes)
ncodes = int(codes_df.notna().sum().sum())
log.append(f"Recoded {ncodes:,} special/non-response values (-9 don't know, -8 refused, -7 does not apply, "
           f"-6/-5/-4 question-specific) to missing across {len(codes)} columns. Original codes saved in nonresponse_codes.csv.")

# integer-valued floats -> nullable Int64
for c in numcols:
    s = df[c].dropna()
    if len(s) and (s == s.round()).all() and c not in {"wstrict", "wmedian", "wweak"}:
        df[c] = df[c].astype("Int64")

# 5. tidy free-text answers
def tidy_cert(s):
    if pd.isna(s): return s
    s = re.sub(r"(?i)\biso\s*-?\s*(\d+)", r"ISO \1", s)
    s = re.sub(r"(?i)\bhaccp\b", "HACCP", s)
    s = s.rstrip(" .;,")
    return s
df["b8x"] = df["b8x"].map(tidy_cert)
for c in [c for c in strcols if c not in ("panel", "eligibility2024", "b8x")]:
    df[c] = df[c].map(lambda s: s[0].upper() + s[1:] if isinstance(s, str) and s else s)
log.append("Standardised certification text (b8x: 'iso 9001'/'Iso 9001' -> 'ISO 9001', HACCP) and capitalised other free text.")

# 6. checks
assert df["idstd"].is_unique and not df.duplicated(["panelid", "year"]).any()
dups = df.drop(columns=["idstd"]).duplicated().sum()
log.append(f"Keys verified: idstd unique, (panelid, year) unique; {dups} fully duplicated rows.")

# 7. derived variables
yr = df["year"].astype(int)
df["interview_date"] = pd.to_datetime(dict(year=df["a14y"], month=df["a14m"], day=df["a14d"]), errors="coerce")
df["in_both_waves"] = (df["panel"] == "2019,2024").astype(int)
df["sector"] = df["stratificationsectorcode"].map(vallab.get("stratificationsectorcode", {}))
df["size_class"] = df["a6a"].map(vallab["a6a"])
df["region"] = df["a3a"].map(vallab["a3a"])
df["questionnaire"] = df["a0"].map(vallab["a0"])
df["firm_age"] = (yr - df["b5"]).astype("Float64")
bad_age = (df["firm_age"] < 0).fillna(False).astype(bool)
df.loc[bad_age, "firm_age"] = np.nan
df["perm_ft_emp"] = df["l1"]
df["sales_lcu"] = df["d2"]
df["ln_sales"] = np.log(df["d2"].where(df["d2"] > 0).astype(float))
df["sales_per_emp"] = (df["d2"] / df["l1"].where(df["l1"] > 0)).astype(float)
df["sales_growth_3y_pct"] = ((df["d2"] / df["n3"].where(df["n3"] > 0)) ** (1/3) - 1).astype(float) * 100
newvars = {"interview_date": "Interview date (a14y/a14m/a14d)",
           "in_both_waves": "1 = firm interviewed in both 2019 and 2024",
           "sector": "Stratification sector (label)", "size_class": "Sampling size class (label)",
           "region": "Region of establishment (label)", "questionnaire": "Questionnaire type (label)",
           "firm_age": "Firm age in survey year (year - b5)", "perm_ft_emp": "Permanent FT employees, end of last FY (l1)",
           "sales_lcu": "Total annual sales last FY, EUR (d2)", "ln_sales": "log(sales_lcu)",
           "sales_per_emp": "Sales per permanent FT employee (d2/l1)",
           "sales_growth_3y_pct": "Annualised sales growth over 3 years, % ((d2/n3)^(1/3)-1)"}
varlab.update(newvars)

# outlier flags (not removed)
def iqr_flag(s, k=3):
    x = np.log(s.where(s > 0).astype(float)); q1, q3 = x.quantile([.25, .75])
    return ((x < q1 - k*(q3-q1)) | (x > q3 + k*(q3-q1))).fillna(False).astype(int)
df["flag_outlier_sales"] = iqr_flag(df["d2"])
df["flag_outlier_sales_per_emp"] = iqr_flag(df["sales_per_emp"])
df["flag_age_inconsistent"] = bad_age.astype(int)
varlab.update({"flag_outlier_sales": "1 = log(d2) outside 3*IQR (kept, not removed)",
               "flag_outlier_sales_per_emp": "1 = log(sales/emp) outside 3*IQR (kept)",
               "flag_age_inconsistent": "1 = b5 later than survey year (firm_age set missing)"})
log.append(f"Added derived vars: {', '.join(newvars)}; flags: {int(df.flag_outlier_sales.sum())} sales outliers, "
           f"{int(df.flag_outlier_sales_per_emp.sum())} sales/emp outliers, {int(bad_age.sum())} inconsistent founding year (outliers flagged, not dropped).")

# reorder: ids, derived, then questionnaire
front = ["idstd", "panelid", "id2019", "id2024", "year", "panel", "in_both_waves", "interview_date",
         "sector", "size_class", "region", "questionnaire", "wstrict", "wmedian", "wweak", "strata"]
derived = [c for c in newvars if c not in front] + [c for c in df if c.startswith("flag_")]
df = df[front + derived + [c for c in df if c not in front + derived]]

# value labels without negative codes, only for categorical cols
vl = {c: {int(k): v for k, v in d.items() if k >= 0} for c, d in vallab.items() if c in df}
vl = {c: d for c, d in vl.items() if d}

# ---- outputs
df.to_csv(OUT / "italy_wbes_2019_2024_clean.csv", index=False)
lab = df.copy()
for c, d in vl.items():
    if c in ("a1",): continue
    lab[c] = lab[c].map(lambda v: d.get(int(v), v) if pd.notna(v) else v)
lab.to_csv(OUT / "italy_wbes_2019_2024_clean_labeled.csv", index=False)
df[df.in_both_waves == 1].sort_values(["panelid", "year"]).to_csv(OUT / "italy_wbes_balanced_panel_2019_2024.csv", index=False)
codes_df.insert(0, "idstd", df["idstd"]); codes_df.insert(1, "year", df["year"])
codes_df.dropna(how="all", subset=codes_df.columns[2:]).to_csv(OUT / "nonresponse_codes.csv", index=False)

dta = df.copy()
for c in dta:
    if str(dta[c].dtype) in ("Int64", "Float64"): dta[c] = dta[c].astype(float)
pyreadstat.write_dta(dta, OUT / "italy_wbes_2019_2024_clean.dta",
                     column_labels=[varlab.get(c, "")[:80] for c in dta],
                     variable_value_labels={c: {float(k): v[:32000] for k, v in d.items()} for c, d in vl.items()},
                     version=15)

cb = pd.DataFrame({
    "variable": df.columns, "label": [varlab.get(c, "") for c in df],
    "type": [str(df[c].dtype) for c in df],
    "wave": ["2019 only" if c.startswith("_2019_") else "2024 only" if c.startswith("_2024_") else "both/derived" for c in df],
    "n_nonmissing": df.notna().sum().values,
    "pct_missing": (df.isna().mean() * 100).round(1).values,
    "n_nonresponse_codes": [int(codes[c].notna().sum()) if c in codes else 0 for c in df],
    "value_labels": ["; ".join(f"{k}={v}" for k, v in vl[c].items()) if c in vl else "" for c in df]})
with pd.ExcelWriter(OUT / "codebook.xlsx") as xw:
    cb.to_excel(xw, "codebook", index=False)
    pd.crosstab(df["panel"], df["year"], margins=True).to_excel(xw, "panel_structure")

(OUT / "cleaning_log.md").write_text(
    f"# WBES Italy 2019-2024 panel - cleaning log\n\nInput: {n0} rows x {k0} cols. "
    f"Output: {df.shape[0]} rows x {df.shape[1]} cols.\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(log, 1)) +
    "\n\nNotes:\n- Weights (wstrict/wmedian/wweak) are cross-sectional for the survey year, not panel weights.\n"
    "- Columns prefixed _2019_/_2024_ were only asked in that wave.\n- Sales/costs are in EUR (local currency, nominal).\n")
print("\n".join(log)); print(df.shape)
